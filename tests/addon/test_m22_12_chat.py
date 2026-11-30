"""M22-12: the addon reads more (`lab/addon/WowLab/Crew.lua`, book schema 4).

Each new read sits behind its own `/wowlab crew` switch, every one off
until the owner turns it on, and only while the crew book is on (ADR-0036
term 2, ADR-0040 (3)): whispers in and out (`whispers`), group invites
(`invites`) and Trade-channel lines that name an item link (`trades`). The
combat switch (`reads.combat`) is kept and shown and reads nothing: which
reads are safe in combat is [verify] in the owner's batched check (M22-O1).

Nothing here runs Lua (L3). Three parts, as in test_m22_04_tooltip_record.py:

1. Source pins. Every chat function is pinned token for token, with the
   handlers (test_lab_addon.py's CREW_CHAT_HANDLERS) and the limits; and
   labelled source scans hold the rules: each keeper hands every value an
   event gave to `secret` before anything else touches it, so a secret
   value is never compared or stored; every chat function starts with the
   on and combat tests, so nothing is read in combat; `reads` is written
   only by the switch command, so every switch is off until turned on.
2. Stub clients. Each pinned function has a line-for-line Python model, and
   a stub stands in for the game (whether the book is on, combat, the
   clock, the home realm, which values the client calls secret). Events are
   played through the models.
3. The two halves together: a book the models filled, written as the game
   writes a saved variable, read back by the desk (`crewbook`, `crewchat`).

CONSTRUCTED INPUT: every name, key, line and time below is invented.
"""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
import test_lab_addon as g

from wowlab_core import crewbook, crewchat

sys.path.insert(0, str(g.ROOT / "lab" / "core" / "tests" / "parser"))
from _crew_build import book as build_book

CREW = g.ADDON / "Crew.lua"
BOOK = g.BOOK
KEY = "Inventeda-Fakerealm"
OTHER = "Inventedb-Fakerealm"
GUID = "Player-9998-0000000A"
T = 1_795_640_000


def _flow(path: Path = CREW) -> g._Flow:
    return g._Flow(path, g._tokens(path))


def _text(flow: g._Flow, label: str) -> str:
    heads = [h for h, lab in flow.labels.items() if lab == label]
    assert len(heads) == 1, (label, len(heads))
    return g._render(flow.tokens[heads[0] : flow.block_end(heads[0]) + 1])


# ─── 1. pins ────────────────────────────────────────────────────────────────

CONSTANTS = (
    "local CREW_SCHEMA = 4",
    "local MAX_WHISPERS = 1000",
    "local MAX_INVITES = 200",
    "local MAX_TRADES = 1000",
    "local CHAT_MAX_BYTES = 255",
    "local KEY_MAX_BYTES = 128",
    "local TRADE_MAX_ITEMS = 8",
    "local TRADE_SAME_LOOK = 50",
    "local CHAT_HEAD_BYTES = 4096",
    "local TRADE_CHANNEL_ID = 2",
)

# Every chat function, as the tokenizer renders it.
CHAT_PINS = {
    "chatText": (
        "function chatText ( value , short ) if not crewOn ( ) then return end if crewBlocked"
        ' ( ) then return end if type ( value ) ~= "string" then return nil end local most = '
        "CHAT_MAX_BYTES if short == true then most = KEY_MAX_BYTES end local head = string . "
        'sub ( value , 1 , CHAT_HEAD_BYTES ) local embeds = string . gsub ( head , "\xe2\x80[\xaa-\xae]" '
        ', "" ) local isolates = string . gsub ( embeds , "\xe2\x81[\xa6-\xa9]" , "" ) local removed = '
        'string . gsub ( isolates , "[%c|]" , "" ) local changed = true while changed do '
        'local again = string . gsub ( removed , "\xe2\x80[\xaa-\xae]" , "" ) local rest = string . gsub '
        '( again , "\xe2\x81[\xa6-\xa9]" , "" ) changed = rest ~= removed removed = rest end local '
        'trimmed = string . match ( removed , "^%s*(.-)%s*$" ) or "" if # trimmed <= most '
        "then return trimmed end local cut = most local after = string . byte ( trimmed , cut"
        " + 1 ) or 0 while cut > 0 and after >= 128 and after < 192 do cut = cut - 1 after = "
        "string . byte ( trimmed , cut + 1 ) or 0 end local kept = string . sub ( trimmed , 1"
        " , cut ) return kept end"
    ),
    "tradeText": (
        "function tradeText ( value ) if not crewOn ( ) then return end if crewBlocked ( ) "
        'then return end if type ( value ) ~= "string" then return nil end local head = '
        "string . sub ( value , 1 , CHAT_HEAD_BYTES ) local linked = string . gsub ( head , "
        '"|H[^|]*|h(%[[^%]|]*%])|h" , "%1" ) local named = string . gsub ( linked , '
        '"|cn[^:|]*:" , "" ) local colours = string . gsub ( named , "|c%x%x%x%x%x%x%x%x" , '
        '"" ) local plain = string . gsub ( colours , "|r" , "" ) return chatText ( plain , '
        "false ) end"
    ),
    "tradeItems": (
        "function tradeItems ( value ) if not crewOn ( ) then return end if crewBlocked ( ) "
        'then return end local items = { } if type ( value ) ~= "string" then return items '
        "end local head = string . sub ( value , 1 , CHAT_HEAD_BYTES ) for id , name in "
        'string . gmatch ( head , "|Hitem:(%d+)[^|]*|h%[([^%]|]*)%]|h" ) do local number = '
        "tonumber ( id ) local label = chatText ( name , false ) if # items < TRADE_MAX_ITEMS"
        ' and type ( number ) == "number" and number > 0 and number < 2147483648 then if type'
        ' ( label ) == "string" and label ~= "" then items [ # items + 1 ] = { id = ns . '
        "Number ( number ) , name = ns . String ( label ) } end end end return items end"
    ),
    "chatKey": (
        "function chatKey ( value ) if not crewOn ( ) then return end if crewBlocked ( ) then"
        ' return end local name = chatText ( value , true ) if type ( name ) ~= "string" or '
        'name == "" then return nil , "empty" end if # name >= KEY_MAX_BYTES then return nil '
        ', "long" end local _ , dashes = string . gsub ( name , "%-" , "" ) if dashes > 1 or '
        'string . find ( name , "^%-" ) ~= nil or string . find ( name , "%-$" ) ~= nil then '
        'return nil , "dashes" end if dashes == 1 then return name end if string . find ( '
        'name , " " , 1 , true ) ~= nil then return nil , "space" end local home = homeRealm '
        '( ) if type ( home ) ~= "string" then return nil , "bare" end if # name + 1 + # home'
        ' > KEY_MAX_BYTES then return nil , "long" end local key = name .. "-" .. home return'
        " key end"
    ),
    "chatGuid": (
        "function chatGuid ( value ) if not crewOn ( ) then return end if crewBlocked ( ) "
        'then return end if type ( value ) ~= "string" then return nil end local guid = '
        'string . match ( value , "^(Player%-%d+%-%x+)$" ) return guid end'
    ),
    "chatOn": (
        "function chatOn ( kind ) if not crewOn ( ) then return end if crewBlocked ( ) then "
        'return end if type ( WowLabCrewDB . reads ) ~= "table" then return false end if kind'
        ' == "whispers" then return WowLabCrewDB . reads . whispers == true elseif kind == '
        '"invites" then return WowLabCrewDB . reads . invites == true elseif kind == "trade" '
        "then return WowLabCrewDB . reads . trade == true end return false end"
    ),
    "addUnkeyed": (
        "function addUnkeyed ( shape ) if not crewOn ( ) then return end if crewBlocked ( ) "
        "then return end WowLabCrewDB . chat_unkeyed = ( ns . Number ( WowLabCrewDB . "
        'chat_unkeyed ) or 0 ) + 1 if type ( WowLabCrewDB . chat_names ) ~= "table" then '
        "WowLabCrewDB . chat_names = { } end local names = WowLabCrewDB . chat_names if shape"
        ' == "bare" then names . bare = ( ns . Number ( names . bare ) or 0 ) + 1 elseif '
        'shape == "space" then names . space = ( ns . Number ( names . space ) or 0 ) + 1 '
        'elseif shape == "dashes" then names . dashes = ( ns . Number ( names . dashes ) or 0'
        ' ) + 1 elseif shape == "long" then names . long = ( ns . Number ( names . long ) or '
        "0 ) + 1 else names . empty = ( ns . Number ( names . empty ) or 0 ) + 1 end end"
    ),
    "addChatSkipped": (
        "function addChatSkipped ( ) if not crewOn ( ) then return end if crewBlocked ( ) "
        "then return end WowLabCrewDB . chat_skipped = ( ns . Number ( WowLabCrewDB . "
        "chat_skipped ) or 0 ) + 1 end"
    ),
    "keepWhisper": (
        "function keepWhisper ( outgoing , said , sender , guid ) if not crewOn ( ) then "
        'return end if crewBlocked ( ) then return end if not chatOn ( "whispers" ) then '
        "return end if secret ( said ) or secret ( sender ) or secret ( guid ) then "
        'addChatSkipped ( ) return end if type ( time ) ~= "function" then return end local '
        'body = chatText ( said , false ) if type ( body ) ~= "string" or body == "" then '
        'return end local key , shape = chatKey ( sender ) if type ( key ) ~= "string" then '
        "addUnkeyed ( shape ) return end local entry = { at = ns . Number ( time ( ) ) , dir "
        '= "in" , who = ns . String ( key ) , text = ns . String ( body ) } if outgoing == '
        'true then entry . dir = "out" end local id = chatGuid ( guid ) if type ( id ) == '
        '"string" then entry . guid = ns . String ( id ) end if type ( WowLabCrewDB . '
        'whispers ) ~= "table" then WowLabCrewDB . whispers = { } end local list = '
        "WowLabCrewDB . whispers while # list >= MAX_WHISPERS do table . remove ( list , 1 ) "
        "end list [ # list + 1 ] = entry end"
    ),
    "keepInvite": (
        "function keepInvite ( sender , guid ) if not crewOn ( ) then return end if "
        'crewBlocked ( ) then return end if not chatOn ( "invites" ) then return end if '
        "secret ( sender ) or secret ( guid ) then addChatSkipped ( ) return end if type ( "
        'time ) ~= "function" then return end local key , shape = chatKey ( sender ) if type '
        '( key ) ~= "string" then addUnkeyed ( shape ) return end local entry = { at = ns . '
        "Number ( time ( ) ) , who = ns . String ( key ) } local id = chatGuid ( guid ) if "
        'type ( id ) == "string" then entry . guid = ns . String ( id ) end if type ( '
        'WowLabCrewDB . invites ) ~= "table" then WowLabCrewDB . invites = { } end local list'
        " = WowLabCrewDB . invites while # list >= MAX_INVITES do table . remove ( list , 1 )"
        " end list [ # list + 1 ] = entry end"
    ),
    "keepTrade": (
        "function keepTrade ( said , sender , zone , base , guid ) if not crewOn ( ) then "
        'return end if crewBlocked ( ) then return end if not chatOn ( "trade" ) then return '
        "end if secret ( said ) or secret ( sender ) or secret ( zone ) or secret ( base ) or"
        ' secret ( guid ) then addChatSkipped ( ) return end if type ( time ) ~= "function" '
        'or type ( said ) ~= "string" then return end local inTrade = false if type ( zone ) '
        '== "number" then if zone == TRADE_CHANNEL_ID then inTrade = true end elseif type ( '
        'base ) == "string" and string . find ( base , "^Trade" ) ~= nil then inTrade = true '
        'end if not inTrade or string . find ( said , "|Hitem:" , 1 , true ) == nil then '
        "return end local body = tradeText ( said ) local items = tradeItems ( said ) if type"
        ' ( body ) ~= "string" or body == "" or # items == 0 then return end local key , '
        'shape = chatKey ( sender ) if type ( key ) ~= "string" then addUnkeyed ( shape ) '
        "return end local now = ns . Number ( time ( ) ) if type ( WowLabCrewDB . trades ) ~="
        ' "table" then WowLabCrewDB . trades = { } end local list = WowLabCrewDB . trades '
        "local first = # list - TRADE_SAME_LOOK + 1 if first < 1 then first = 1 end for i = #"
        ' list , first , - 1 do local held = list [ i ] if type ( held ) == "table" and held '
        ". who == key and held . text == body then local times = ns . Number ( held . times )"
        " or 1 if times < 1000000000 then held . times = times + 1 end held . at = now return"
        " end end while # list >= MAX_TRADES do table . remove ( list , 1 ) end local entry ="
        " { at = now , first = now , who = ns . String ( key ) , text = ns . String ( body ) "
        ", times = 1 , items = items } local id = chatGuid ( guid ) if type ( id ) == "
        '"string" then entry . guid = ns . String ( id ) end list [ # list + 1 ] = entry end'
    ),
    "armChat": (
        "function armChat ( ) if not crewOn ( ) then return end if crewBlocked ( ) then "
        'return end if chatOn ( "whispers" ) and not whispersArmed then whispersArmed = true '
        'if not ns . On ( "CHAT_MSG_WHISPER" , onWhisperIn ) then chatAbsent = "the client '
        'does not know the whisper events, so no whisper is kept" end if not ns . On ( '
        '"CHAT_MSG_WHISPER_INFORM" , onWhisperOut ) then chatAbsent = "the client does not '
        'know the event of a whisper you send, so no sent whisper is kept" end end if chatOn '
        '( "invites" ) and not invitesArmed then invitesArmed = true if not ns . On ( '
        '"PARTY_INVITE_REQUEST" , onInvite ) then chatAbsent = "the client does not know the '
        'group invite event, so no invite is kept" end end if chatOn ( "trade" ) and not '
        'tradeArmed then tradeArmed = true if not ns . On ( "CHAT_MSG_CHANNEL" , onChannel ) '
        'then chatAbsent = "the client does not know the channel event, so no Trade line is '
        'kept" end end end'
    ),
    "heldIn": (
        'function heldIn ( list ) if type ( list ) ~= "table" then return 0 end return # list end'
    ),
    "chatSaid": (
        "function chatSaid ( ) if not crewOn ( ) then return end if crewBlocked ( ) then "
        'return end local whispers = "whispers off" local invites = "invites off" local trade'
        ' = "Trade lines off" local combat = "combat reads off" if chatOn ( "whispers" ) then'
        " local held = ns . Number ( heldIn ( WowLabCrewDB . whispers ) ) or 0 whispers = "
        '"whispers on (" .. plural ( held , "line" , "lines" ) .. " kept)" end if chatOn ( '
        '"invites" ) then local held = ns . Number ( heldIn ( WowLabCrewDB . invites ) ) or 0'
        ' invites = "invites on (" .. plural ( held , "invite" , "invites" ) .. " kept)" end '
        'if chatOn ( "trade" ) then local held = ns . Number ( heldIn ( WowLabCrewDB . trades'
        ' ) ) or 0 trade = "Trade lines on (" .. plural ( held , "line" , "lines" ) .. " '
        'kept)" end if type ( WowLabCrewDB . reads ) == "table" and WowLabCrewDB . reads . '
        'combat == true then combat = "combat reads on (nothing is read in combat yet)" end '
        'say ( "chat: " .. whispers .. ", " .. invites .. ", " .. trade .. ", " .. combat .. '
        '"." ) local unkeyed = ns . Number ( WowLabCrewDB . chat_unkeyed ) or 0 if unkeyed > '
        '0 then say ( plural ( unkeyed , "chat line was" , "chat lines were" ) .. " not kept:'
        " the sender's name gave no key (not yet confirmed).\" ) end local hidden = ns . "
        "Number ( WowLabCrewDB . chat_skipped ) or 0 if hidden > 0 then say ( plural ( hidden"
        ' , "chat line was" , "chat lines were" ) .. " not kept: the game marked a value '
        'secret." ) end if chatAbsent ~= nil then say ( "not recording chat: " .. chatAbsent '
        '.. "." ) end end'
    ),
    "chatCommand": (
        "function chatCommand ( kind , word ) if not crewOn ( ) then return end if "
        'crewBlocked ( ) then return end if word ~= "on" and word ~= "off" then chatSaid ( ) '
        'say ( "/wowlab crew whispers | invites | trade | combat  on | off  (each off until '
        'you turn it on)" ) return true end if type ( WowLabCrewDB . reads ) ~= "table" then '
        "WowLabCrewDB . reads = { } end local reads = WowLabCrewDB . reads local value = nil "
        'if word == "on" then value = true end if kind == "whispers" then reads . whispers = '
        'value elseif kind == "invites" then reads . invites = value elseif kind == "trade" '
        'then reads . trade = value elseif kind == "combat" then reads . combat = value end '
        'local label = "combat" if kind == "whispers" then label = "whispers" elseif kind == '
        '"invites" then label = "invites" elseif kind == "trade" then label = "trade" end if '
        'word == "off" then say ( label .. " off: nothing more of it is kept; what the book '
        'holds is kept. " .. KEPT ) return true end if kind == "whispers" then say ( '
        'WHISPERS_TERMS ) elseif kind == "invites" then say ( INVITES_TERMS ) elseif kind == '
        '"trade" then say ( TRADE_TERMS ) else say ( COMBAT_TERMS ) end say ( "/wowlab crew "'
        ' .. label .. " off stops it. " .. KEPT ) armChat ( ) return true end'
    ),
}

# The functions that read what an event gave, and the event values each
# takes (after its first, the direction of a whisper).
KEEPERS = {
    "keepWhisper": ("said", "sender", "guid"),
    "keepInvite": ("sender", "guid"),
    "keepTrade": ("said", "sender", "zone", "base", "guid"),
}


def test_m22_12_the_chat_code_is_the_pinned_code() -> None:
    flow = _flow()
    for label, pinned in CHAT_PINS.items():
        assert _text(flow, label) == pinned, label
    rendered = g._render(flow.tokens)
    for decl in CONSTANTS:
        assert rendered.count(decl) == 1, decl
    for name, pinned in g.CREW_CHAT_HANDLERS.items():
        assert "local " + _text(flow, name) == pinned, name
    # The limits are the desk's.
    assert (crewchat.MAX_WHISPERS, crewchat.MAX_INVITES, crewchat.MAX_TRADES) == (1000, 200, 1000)
    assert (crewchat.CHAT_MAX_BYTES, crewchat.KEY_MAX_BYTES) == (255, 128)
    assert crewchat.TRADE_MAX_ITEMS == 8


def _secret_first_problems(path: Path = CREW) -> list[str]:
    """In each keeper, the first statement after the on, combat and switch
    tests is one `if` whose condition is `secret(x)` for every event value,
    joined by `or`, and whose body counts the skip and returns; no event
    value appears before it."""
    flow = _flow(path)
    problems: list[str] = []
    for label, values in KEEPERS.items():
        text = _text(flow, label)
        params = text[text.index("(") + 1 : text.index(")")].replace(" ", "").split(",")
        if params[-len(values) :] != list(values):
            problems.append(f"{label}: its event values are not {values}")
            continue
        head = text[: text.index(") ") + 2]
        kind = {"keepWhisper": "whispers", "keepInvite": "invites", "keepTrade": "trade"}[label]
        test = " or ".join(f"secret ( {v} )" for v in values)
        lead = (
            f'{head}{g.CREW_GATE} if not chatOn ( "{kind}" ) then return end '
            f"if {test} then addChatSkipped ( ) return end "
        )
        if not text.startswith(lead):
            problems.append(f"{label}: does not start with the gate and the secret test")
            continue
        before = text[len(head) : len(lead)]
        for v in values:
            if before.count(f" {v} ") != 1:  # only inside its secret()
                problems.append(f"{label}: {v} is used before its secret test")
    return problems


def test_m22_12_every_event_value_meets_secret_first() -> None:
    """Labelled source scan: a value the client calls secret is never
    compared, measured or stored (ADR-0026), because each keeper hands every
    event value to `secret` first and returns on a secret one; and the
    handlers (pinned whole) hand the values on untouched."""
    assert _secret_first_problems() == []


_SECRET_EDITS = {
    "a value left out of the secret test": (
        "    if secret(said) or secret(sender) or secret(guid) then\n",
        "    if secret(sender) or secret(guid) then\n",
    ),
    "a value compared before the secret test": (
        '    if not chatOn("invites") then\n',
        '    if sender == "x" then\n        return\n    end\n    if not chatOn("invites") then\n',
    ),
    "the secret test after a use": (
        '    if not chatOn("trade") then\n        return\n    end\n',
        '    if not chatOn("trade") then\n        return\n    end\n'
        '    if type(said) ~= "string" then\n        return\n    end\n',
    ),
}


@pytest.mark.parametrize("tag", sorted(_SECRET_EDITS))
def test_m22_12_constructed_secret_edits_fail(tag: str, tmp_path: Path) -> None:
    """CONSTRUCTED edits of the real file, each refused by the scan."""
    old, new = _SECRET_EDITS[tag]
    real = CREW.read_text(encoding="utf-8")
    assert real.count(old) == 1, tag
    edited = tmp_path / "Crew.lua"
    edited.write_text(real.replace(old, new), encoding="utf-8")
    assert _secret_first_problems(edited), tag


def test_m22_12_every_chat_function_reads_nothing_in_combat() -> None:
    """Labelled source scan: every chat function that can see an event's
    value, the client's clock or the book starts with the on and combat
    tests (`heldIn` only measures a table it is handed); the handlers too,
    so a line that arrives in combat is not read."""
    flow = _flow()
    for label in [*CHAT_PINS, *g.CREW_CHAT_HANDLERS]:
        if label == "heldIn":
            continue
        (head,) = [h for h, lab in flow.labels.items() if lab == label]
        assert g._crew_gated(flow, head), label


def test_m22_12_every_switch_is_off_until_turned_on() -> None:
    """Labelled source scan (ADR-0036 term 2): `reads` is created and set
    only by the switch command, each switch only to `true` (on) or nil
    (off); the book `/wowlab crew on` creates holds no `reads`; every test
    of a switch is `== true`, so a missing table or a missing field is off;
    and the combat switch is only shown, never tested before a read."""
    flow = _flow()
    t = flow.tokens
    rendered = g._render(t)
    writes = [
        (flow.label_at(ts), g._render(t[ts : ts + 6]))
        for root, ts in flow.rebound
        if root.startswith(f"{BOOK}.reads") or root.startswith("reads.")
    ]
    assert writes and all(label == "chatCommand" for label, _ in writes), writes
    command = _text(flow, "chatCommand")
    assert 'local value = nil if word == "on" then value = true end' in command
    assert command.count("= value") == 4
    on_block = _text(flow, g.CREW_COMMAND)
    created = on_block[on_block.index(f"{BOOK} = {{") : on_block.index('say ( "a new, empty')]
    assert "reads" not in created
    for kind in ("whispers", "invites", "trade"):
        assert rendered.count(f"{BOOK} . reads . {kind} == true") == 1, kind
        assert rendered.count(f"reads . {kind}") == 2, kind  # the test and the switch
    assert rendered.count("reads . combat") == 2  # chatSaid's line and the switch
    assert "reads . combat == true" in _text(flow, "chatSaid")


def test_m22_12_the_notices_say_what_is_kept_and_where() -> None:
    """Each switch's notice (ADR-0036 term 2) is a file-level local built
    from string literals only, and says what it keeps, where, and that
    nothing is sent."""
    source = CREW.read_text(encoding="utf-8")
    flow = _flow()
    t = flow.tokens
    for name in ("CHAT_WHERE", "WHISPERS_TERMS", "INVITES_TERMS", "TRADE_TERMS", "COMBAT_TERMS"):
        (k,) = [
            k
            for k in range(len(t) - 2)
            if t[k].text == "local" and t[k + 1].text == name and t[k + 2].text == "="
        ]
        assert flow.function_at(k) is None, name
        j = k + 3
        while j < len(t) and (t[j].kind == "string" or t[j].text in {"..", "CHAT_WHERE"}):
            j += 1
        assert t[j].text == "local", name  # the next declaration: nothing else in it
    where = re.search(r"local CHAT_WHERE = (.*?)\nlocal WHISPERS", source, re.S)
    assert where is not None
    words = " ".join(re.findall(r'"([^"]*)"', where.group(1)))
    for phrase in (
        "WowLab.lua",
        "snapshots",
        "crew database",
        "WowLab and wowlab send nothing",
        "CurseForge",
        "combat",
        "marks secret",
    ):
        assert phrase in words, phrase
    # Each notice names the game's ID for the character (the GUID it keeps);
    # Battle.net whispers are not kept; a Trade line must link an item.
    flat = " ".join(source.split())
    for name in ("WHISPERS_TERMS", "INVITES_TERMS", "TRADE_TERMS"):
        notice = flat[flat.index(f"local {name} = ") :]
        notice = notice[: notice.index(".. CHAT_WHERE")]
        assert "the game's ID for the character" in notice, name
    assert '"not kept. "' in flat and "Battle.net whispers are" in flat
    assert "line that links an item" in flat


def test_m22_12_the_readme_names_the_switches_and_the_events() -> None:
    readme = " ".join(g.README.read_text(encoding="utf-8").split())
    for phrase in (
        "/wowlab crew whispers on",
        "/wowlab crew invites on",
        "/wowlab crew trade on",
        "/wowlab crew combat on",
        "CHAT_MSG_WHISPER",
        "CHAT_MSG_WHISPER_INFORM",
        "PARTY_INVITE_REQUEST",
        "CHAT_MSG_CHANNEL",
    ):
        assert phrase in readme, phrase


# ─── 2. stub clients and the models ─────────────────────────────────────────


class Secret:
    """A value the client calls secret. Comparing, measuring or using it as
    text fails the test: the models may only hand it to `secret`."""

    def __init__(self, inner: object) -> None:
        self._inner = inner

    def __eq__(self, other: object) -> bool:
        raise AssertionError("a secret value was compared")

    def __hash__(self) -> int:
        raise AssertionError("a secret value was hashed")

    def __bool__(self) -> bool:
        raise AssertionError("a secret value was tested")

    def __len__(self) -> int:
        raise AssertionError("a secret value was measured")


@dataclass
class Client:
    """What the chat code reads: the book (WowLabCrewDB as loaded; None:
    never turned on), combat, the clock, the home realm `homeRealm` finds,
    and which events are registered."""

    book: dict[str, Any] | None = field(
        default_factory=lambda: {"schema": 4, "on": True, "players": {}, "current": {}}
    )
    combat: bool = False
    now: int | None = T
    home: bytes | None = None
    armed: set[str] = field(default_factory=set)
    said: list[str] = field(default_factory=list)


def _gate(c: Client) -> bool:
    """crewOn and crewBlocked."""
    return (
        isinstance(c.book, dict)
        and c.book.get("schema") == 4
        and c.book.get("on") is True
        and not c.combat
    )


def secret(value: object) -> bool:
    return isinstance(value, Secret)


def add_chat_skipped(c: Client) -> None:
    """`addChatSkipped`, line for line."""
    if not _gate(c):
        return
    assert c.book is not None
    c.book["chat_skipped"] = int(c.book.get("chat_skipped") or 0) + 1


SHAPES = ("bare", "space", "dashes", "long")


def add_unkeyed(c: Client, shape: str | None) -> None:
    """`addUnkeyed`, line for line: the count, and the shape's."""
    if not _gate(c):
        return
    assert c.book is not None
    c.book["chat_unkeyed"] = int(c.book.get("chat_unkeyed") or 0) + 1
    names = c.book.setdefault("chat_names", {})
    label = shape if shape in SHAPES else "empty"
    names[label] = int(names.get(label) or 0) + 1


CHAT_MAX_BYTES = 255
KEY_MAX_BYTES = 128
CHAT_HEAD_BYTES = 4096
TRADE_MAX_ITEMS = 8
TRADE_SAME_LOOK = 50
TRADE_CHANNEL_ID = 2
MAX_WHISPERS = 1000
MAX_INVITES = 200
MAX_TRADES = 1000
_SPACE = rb"[ \t\n\v\f\r]"  # Lua's %s (C isspace)


def chat_text(c: Client, value: object, short: bool) -> bytes | None:
    """`chatText`, line for line (Lua strings are bytes)."""
    if not _gate(c):
        return None
    if not isinstance(value, bytes):
        return None
    most = KEY_MAX_BYTES if short is True else CHAT_MAX_BYTES
    head = value[:CHAT_HEAD_BYTES]
    embeds = re.sub(rb"\xe2\x80[\xaa-\xae]", b"", head)
    isolates = re.sub(rb"\xe2\x81[\xa6-\xa9]", b"", embeds)
    removed = re.sub(rb"[\x00-\x1f\x7f|]", b"", isolates)
    changed = True
    while changed:
        again = re.sub(rb"\xe2\x80[\xaa-\xae]", b"", removed)
        rest = re.sub(rb"\xe2\x81[\xa6-\xa9]", b"", again)
        changed = rest != removed
        removed = rest
    m = re.match(_SPACE + rb"*(.*?)" + _SPACE + rb"*\Z", removed, re.S)
    trimmed = m.group(1) if m else b""
    if len(trimmed) <= most:
        return trimmed
    cut = most
    after = trimmed[cut] if cut < len(trimmed) else 0
    while cut > 0 and 128 <= after < 192:
        cut -= 1
        after = trimmed[cut] if cut < len(trimmed) else 0
    return trimmed[:cut]


def trade_text(c: Client, value: object) -> bytes | None:
    """`tradeText`, line for line."""
    if not _gate(c):
        return None
    if not isinstance(value, bytes):
        return None
    head = value[:CHAT_HEAD_BYTES]
    linked = re.sub(rb"\|H[^|]*\|h(\[[^\]|]*\])\|h", rb"\1", head)
    named = re.sub(rb"\|cn[^:|]*:", b"", linked)
    colours = re.sub(rb"\|c[0-9A-Fa-f]{8}", b"", named)
    plain = re.sub(rb"\|r", b"", colours)
    return chat_text(c, plain, False)


def trade_items(c: Client, value: object) -> list[dict[str, Any]] | None:
    """`tradeItems`, line for line."""
    if not _gate(c):
        return None
    items: list[dict[str, Any]] = []
    if not isinstance(value, bytes):
        return items
    head = value[:CHAT_HEAD_BYTES]
    for m in re.finditer(rb"\|Hitem:([0-9]+)[^|]*\|h\[([^\]|]*)\]\|h", head):
        number = int(m.group(1))
        label = chat_text(c, m.group(2), False)
        # Lua's two nested `if`s, as one.
        fits = len(items) < TRADE_MAX_ITEMS and 0 < number < 2147483648
        if fits and isinstance(label, bytes) and label != b"":
            items.append({"id": number, "name": label})
    return items


def chat_key(c: Client, value: object) -> tuple[bytes | None, str | None]:
    """`chatKey`, line for line: the key, or nil and the name's shape."""
    if not _gate(c):
        return None, None
    name = chat_text(c, value, True)
    if not isinstance(name, bytes) or name == b"":
        return None, "empty"
    if len(name) >= KEY_MAX_BYTES:
        return None, "long"
    dashes = name.count(b"-")
    if dashes > 1 or name.startswith(b"-") or name.endswith(b"-"):
        return None, "dashes"
    if dashes == 1:
        return name, None
    if b" " in name:
        return None, "space"
    home = c.home  # homeRealm(), gated as this is
    if not isinstance(home, bytes):
        return None, "bare"
    if len(name) + 1 + len(home) > KEY_MAX_BYTES:
        return None, "long"
    return name + b"-" + home, None


def chat_guid(c: Client, value: object) -> bytes | None:
    """`chatGuid`, line for line (Lua's `$` is the very end)."""
    if not _gate(c):
        return None
    if not isinstance(value, bytes):
        return None
    m = re.match(rb"(Player-[0-9]+-[0-9A-Fa-f]+)\Z", value)
    return m.group(1) if m else None


def chat_on(c: Client, kind: str) -> bool | None:
    """`chatOn`, line for line."""
    if not _gate(c):
        return None
    assert c.book is not None
    reads = c.book.get("reads")
    if not isinstance(reads, dict):
        return False
    if kind in ("whispers", "invites", "trade"):
        return reads.get(kind) is True
    return False


def _list(c: Client, name: str, most: int) -> list[Any]:
    assert c.book is not None
    if not isinstance(c.book.get(name), list):
        c.book[name] = []
    held: list[Any] = c.book[name]
    while len(held) >= most:
        held.pop(0)
    return held


def keep_whisper(c: Client, outgoing: bool, said: object, sender: object, guid: object) -> None:
    """`keepWhisper`, line for line."""
    if not _gate(c) or not chat_on(c, "whispers"):
        return
    if secret(said) or secret(sender) or secret(guid):
        add_chat_skipped(c)
        return
    if c.now is None:
        return
    body = chat_text(c, said, False)
    if not isinstance(body, bytes) or body == b"":
        return
    key, shape = chat_key(c, sender)
    if not isinstance(key, bytes):
        add_unkeyed(c, shape)
        return
    entry: dict[str, Any] = {"at": c.now, "dir": "in", "who": key, "text": body}
    if outgoing is True:
        entry["dir"] = "out"
    gid = chat_guid(c, guid)
    if isinstance(gid, bytes):
        entry["guid"] = gid
    _list(c, "whispers", MAX_WHISPERS).append(entry)


def keep_invite(c: Client, sender: object, guid: object) -> None:
    """`keepInvite`, line for line."""
    if not _gate(c) or not chat_on(c, "invites"):
        return
    if secret(sender) or secret(guid):
        add_chat_skipped(c)
        return
    if c.now is None:
        return
    key, shape = chat_key(c, sender)
    if not isinstance(key, bytes):
        add_unkeyed(c, shape)
        return
    entry: dict[str, Any] = {"at": c.now, "who": key}
    gid = chat_guid(c, guid)
    if isinstance(gid, bytes):
        entry["guid"] = gid
    _list(c, "invites", MAX_INVITES).append(entry)


def keep_trade(
    c: Client, said: object, sender: object, zone: object, base: object, guid: object
) -> None:
    """`keepTrade`, line for line."""
    if not _gate(c) or not chat_on(c, "trade"):
        return
    if secret(said) or secret(sender) or secret(zone) or secret(base) or secret(guid):
        add_chat_skipped(c)
        return
    if c.now is None or not isinstance(said, bytes):
        return
    in_trade = False
    if isinstance(zone, (int, float)) and not isinstance(zone, bool):
        if zone == TRADE_CHANNEL_ID:
            in_trade = True
    elif isinstance(base, bytes) and base.startswith(b"Trade"):
        in_trade = True
    if not in_trade or b"|Hitem:" not in said:
        return
    body = trade_text(c, said)
    items = trade_items(c, said)
    if not isinstance(body, bytes) or body == b"" or not items:
        return
    key, shape = chat_key(c, sender)
    if not isinstance(key, bytes):
        add_unkeyed(c, shape)
        return
    now = c.now
    assert c.book is not None
    if not isinstance(c.book.get("trades"), list):
        c.book["trades"] = []
    held_list: list[Any] = c.book["trades"]
    first = max(len(held_list) - TRADE_SAME_LOOK + 1, 1)
    for i in range(len(held_list), first - 1, -1):
        held = held_list[i - 1]
        if isinstance(held, dict) and held.get("who") == key and held.get("text") == body:
            times = held.get("times") if isinstance(held.get("times"), int) else 1
            if times < 1_000_000_000:
                held["times"] = times + 1
            held["at"] = now
            return
    while len(held_list) >= MAX_TRADES:
        held_list.pop(0)
    entry: dict[str, Any] = {
        "at": now,
        "first": now,
        "who": key,
        "text": body,
        "times": 1,
        "items": items,
    }
    gid = chat_guid(c, guid)
    if isinstance(gid, bytes):
        entry["guid"] = gid
    held_list.append(entry)


def chat_command(c: Client, kind: str, word: str) -> bool | None:
    """`chatCommand`'s effect on the book, line for line (what it says
    aside)."""
    if not _gate(c):
        return None
    assert c.book is not None
    if word not in ("on", "off"):
        return True
    if not isinstance(c.book.get("reads"), dict):
        c.book["reads"] = {}
    reads = c.book["reads"]
    value = True if word == "on" else None
    if kind in ("whispers", "invites", "trade", "combat"):
        if value is None:
            reads.pop(kind, None)
        else:
            reads[kind] = value
    if word == "on":
        arm_chat(c)
    return True


_HANDLER_EVENTS = {
    "whispers": ("CHAT_MSG_WHISPER", "CHAT_MSG_WHISPER_INFORM"),
    "invites": ("PARTY_INVITE_REQUEST",),
    "trade": ("CHAT_MSG_CHANNEL",),
}


def arm_chat(c: Client) -> None:
    """`armChat`: each switch's events, once, while the book is on and out
    of combat."""
    if not _gate(c):
        return
    for kind, events in _HANDLER_EVENTS.items():
        if chat_on(c, kind):
            c.armed.update(events)


def fire(c: Client, event: str, *payload: object) -> None:
    """The client fires `event` with `payload` (its documented positions,
    from 1); a handler runs only when the event is registered, and hands on
    exactly the values CREW_CHAT_HANDLERS names."""
    if event not in c.armed:
        return
    if not _gate(c):  # the handler's own on and combat tests
        return
    p = list(payload) + [None] * 13

    def at(n: int) -> object:
        return p[n - 1]

    if event == "CHAT_MSG_WHISPER":
        keep_whisper(c, False, at(1), at(2), at(12))
    elif event == "CHAT_MSG_WHISPER_INFORM":
        keep_whisper(c, True, at(1), at(2), at(12))
    elif event == "PARTY_INVITE_REQUEST":
        keep_invite(c, at(1), at(7))
    elif event == "CHAT_MSG_CHANNEL":
        keep_trade(c, at(1), at(2), at(7), at(9), at(12))


def _whisper(text: bytes, name: bytes = KEY.encode(), guid: object = GUID.encode()) -> list[Any]:
    return [text, name, b"", b"", b"", b"", 0, 0, b"", 0, 1, guid]


def _channel(
    text: bytes, *, zone: object = 2, base: object = b"Trade - City", name: bytes = KEY.encode()
) -> list[Any]:
    return [text, name, b"", b"2. Trade - City", b"", b"", zone, 2, base, 0, 1, GUID.encode()]


LINK = b"|cff1eff00|Hitem:2091::::::::29:::::::|h[Invented Dust]|h|r"


def _on(*kinds: str) -> Client:
    c = Client()
    for kind in kinds:
        chat_command(c, kind, "on")
    return c


def test_m22_12_a_book_that_is_never_turned_on_keeps_nothing() -> None:
    c = Client(book=None)
    assert chat_command(c, "whispers", "on") is None
    arm_chat(c)
    assert c.armed == set() and c.book is None


def test_m22_12_with_the_book_on_every_switch_is_off_and_nothing_is_registered() -> None:
    """The book on, no switch turned on: no chat event is registered, and
    a whisper, an invite and a Trade line keep nothing (term 2)."""
    c = Client()
    arm_chat(c)
    assert c.armed == set()
    c.armed |= {"CHAT_MSG_WHISPER", "PARTY_INVITE_REQUEST", "CHAT_MSG_CHANNEL"}  # even so
    fire(c, "CHAT_MSG_WHISPER", *_whisper(b"hello"))
    fire(c, "PARTY_INVITE_REQUEST", KEY.encode(), 0, 0, 0, 0, 0, GUID.encode())
    fire(c, "CHAT_MSG_CHANNEL", *_channel(b"WTS " + LINK + b" 5g"))
    assert c.book is not None
    assert not {"whispers", "invites", "trades", "reads"} & set(c.book)


def test_m22_12_each_switch_registers_only_its_own_events() -> None:
    c = _on("invites")
    assert c.armed == {"PARTY_INVITE_REQUEST"}
    chat_command(c, "combat", "on")
    assert c.armed == {"PARTY_INVITE_REQUEST"}  # the combat switch registers nothing
    assert c.book is not None and c.book["reads"] == {"invites": True, "combat": True}
    chat_command(c, "invites", "off")
    assert c.book["reads"] == {"combat": True}
    fire(c, "PARTY_INVITE_REQUEST", KEY.encode())
    assert "invites" not in c.book  # registered, but the switch is off


def test_m22_12_whispers_in_and_out_with_time_and_name() -> None:
    c = _on("whispers")
    fire(c, "CHAT_MSG_WHISPER", *_whisper(b"  hello there  "))
    c.now = T + 5
    fire(c, "CHAT_MSG_WHISPER_INFORM", *_whisper(b"hi", name=OTHER.encode(), guid=None))
    assert c.book is not None
    assert c.book["whispers"] == [
        {"at": T, "dir": "in", "who": KEY.encode(), "text": b"hello there", "guid": GUID.encode()},
        {"at": T + 5, "dir": "out", "who": OTHER.encode(), "text": b"hi"},
    ]


def test_m22_12_a_name_without_a_realm_takes_the_home_realm_or_is_counted() -> None:
    c = _on("whispers")
    fire(c, "CHAT_MSG_WHISPER", *_whisper(b"one", name=b"Inventeda"))
    assert c.book is not None and "whispers" not in c.book
    assert c.book["chat_unkeyed"] == 1 and c.book["chat_names"] == {"bare": 1}
    c.home = b"Fakerealm"
    fire(c, "CHAT_MSG_WHISPER", *_whisper(b"two", name=b"Inventeda"))
    assert [w["who"] for w in c.book["whispers"]] == [KEY.encode()]


@pytest.mark.parametrize("position", [1, 2, 12])
def test_m22_12_a_secret_value_is_never_compared_or_stored(position: int) -> None:
    """A value the client calls secret, at any position a handler reads:
    the line is skipped and counted, and `Secret` proves it was handed
    only to `secret` (comparing it would fail the test)."""
    c = _on("whispers", "invites", "trade")
    payload = _whisper(b"hidden")
    payload[position - 1] = Secret(payload[position - 1])
    fire(c, "CHAT_MSG_WHISPER", *payload)
    invite: list[Any] = [KEY.encode(), 0, 0, 0, 0, 0, GUID.encode()]
    if position in (1, 2):
        invite[0] = Secret(invite[0])
    fire(c, "PARTY_INVITE_REQUEST", *invite)
    assert c.book is not None
    assert "whispers" not in c.book
    # The whisper is skipped; the invite too when its name is the secret one.
    # Counted apart from the roster's `skipped`.
    assert c.book["chat_skipped"] == (2 if position in (1, 2) else 1)
    assert "skipped" not in c.book
    if position not in (1, 2):
        assert len(c.book["invites"]) == 1


@pytest.mark.parametrize("position", [1, 2, 7, 9, 12])
def test_m22_12_a_secret_trade_value_is_never_compared_or_stored(position: int) -> None:
    c = _on("trade")
    payload = _channel(b"WTS " + LINK + b" 5g")
    payload[position - 1] = Secret(payload[position - 1])
    fire(c, "CHAT_MSG_CHANNEL", *payload)
    assert c.book is not None and "trades" not in c.book and c.book["chat_skipped"] == 1


def test_m22_12_nothing_is_read_in_combat() -> None:
    """In combat every handler returns at its combat test: nothing is read,
    not even to count (a Secret in combat is never touched)."""
    c = _on("whispers", "invites", "trade")
    c.combat = True
    fire(c, "CHAT_MSG_WHISPER", *_whisper(Secret(b"x")))  # type: ignore[arg-type]
    fire(c, "PARTY_INVITE_REQUEST", Secret(KEY.encode()))
    fire(c, "CHAT_MSG_CHANNEL", *_channel(b"WTS " + LINK))
    assert c.book is not None
    assert not {"whispers", "invites", "trades", "skipped", "chat_skipped"} & set(c.book)
    # Turning a switch on in combat changes nothing and registers nothing.
    c2 = Client(combat=True)
    assert chat_command(c2, "whispers", "on") is None and c2.armed == set()


@pytest.mark.parametrize(
    ("raw", "kept"),
    [
        (b"a\x07b|cff00ff00c\r\nd", b"abcff00ff00cd"),
        (b"\xe2\x80\xaereversed\xe2\x81\xa6x", b"reversedx"),
        (b"   ", b""),
        (b"x" * 300, b"x" * 255),
        # A two-byte character across the bound is cut before its first byte.
        (b"x" * 254 + "é".encode() + b"tail", b"x" * 254),
        (b"x" * 253 + "é".encode() + b"tail", b"x" * 253 + "é".encode()),
    ],
)
def test_m22_12_chat_text_is_bounded_in_length_and_characters(raw: bytes, kept: bytes) -> None:
    c = Client()
    assert chat_text(c, raw, False) == kept
    got = chat_text(c, raw, False)
    assert got is not None and len(got) <= CHAT_MAX_BYTES
    assert not re.search(rb"[\x00-\x1f\x7f|]", got)
    got.decode("utf-8")  # never cut inside a character


@pytest.mark.parametrize(
    ("name", "shape"),
    [
        (b"Inventeda-Second-Fake Realm-US", "dashes"),  # a four-part name
        (b"-Fakerealm", "dashes"),
        (b"Inventeda-", "dashes"),
        (b"Inventeda Second", "space"),
        (b"Inventeda", "bare"),
        (b"   ", "empty"),
    ],
)
def test_m22_12_a_name_that_gives_no_key_counts_only_its_shape(name: bytes, shape: str) -> None:
    """The name is never kept: only how many lines gave no key, by shape."""
    c = _on("whispers")
    fire(c, "CHAT_MSG_WHISPER", *_whisper(b"hi", name=name))
    assert c.book is not None and "whispers" not in c.book
    assert c.book["chat_unkeyed"] == 1 and c.book["chat_names"] == {shape: 1}
    assert name.strip() == b"" or name not in repr(c.book).encode()


def test_m22_12_a_name_is_bounded_to_the_key_size() -> None:
    """A name as long as the bound (cut, so its realm may be gone) and one
    the home realm would take past it give no key: counted, not kept."""
    c = _on("whispers")
    c.home = b"Fakerealm"
    fire(c, "CHAT_MSG_WHISPER", *_whisper(b"hi", name=b"A" * 200 + b"-Fakerealm"))
    fire(c, "CHAT_MSG_WHISPER", *_whisper(b"hi", name=b"A" * 120))
    assert c.book is not None and "whispers" not in c.book
    assert c.book["chat_unkeyed"] == 2 and c.book["chat_names"] == {"long": 2}
    fire(c, "CHAT_MSG_WHISPER", *_whisper(b"hi", name=b"A" * 118))
    (entry,) = c.book["whispers"]
    assert len(entry["who"]) == KEY_MAX_BYTES
    assert crewchat.key_ok(entry["who"].decode())


def test_m22_12_a_trade_line_is_kept_only_in_trade_and_only_with_an_item_link() -> None:
    c = _on("trade")
    fire(c, "CHAT_MSG_CHANNEL", *_channel(b"WTS dust 5g"))  # no link
    fire(c, "CHAT_MSG_CHANNEL", *_channel(b"WTS " + LINK, zone=1, base=b"General - City"))
    assert c.book is not None and "trades" not in c.book
    # A player's channel named "Trade..." gives the number 0: not Trade.
    fire(c, "CHAT_MSG_CHANNEL", *_channel(b"WTS " + LINK, zone=0, base=b"Tradeskills"))
    assert "trades" not in c.book
    fire(c, "CHAT_MSG_CHANNEL", *_channel(b"WTS " + LINK + b" 5g each", zone=None))  # by its name
    fire(c, "CHAT_MSG_CHANNEL", *_channel(b"WTB " + LINK, base=None))  # by its number
    texts = [t["text"] for t in c.book["trades"]]
    assert texts == [b"WTS [Invented Dust] 5g each", b"WTB [Invented Dust]"]
    assert c.book["trades"][0]["items"] == [{"id": 2091, "name": b"Invented Dust"}]


def test_m22_12_the_same_trade_line_again_counts_once_more() -> None:
    c = _on("trade")
    line = _channel(b"WTS " + LINK + b" 5g")
    fire(c, "CHAT_MSG_CHANNEL", *line)
    c.now = T + 60
    fire(c, "CHAT_MSG_CHANNEL", *line)
    assert c.book is not None
    (entry,) = c.book["trades"]
    assert (entry["first"], entry["at"], entry["times"]) == (T, T + 60, 2)


def test_m22_12_each_list_keeps_its_limit_the_oldest_dropped() -> None:
    c = _on("whispers", "invites")
    for n in range(MAX_WHISPERS + 3):
        c.now = T + n
        fire(c, "CHAT_MSG_WHISPER", *_whisper(b"line %d" % n))
    for n in range(MAX_INVITES + 2):
        c.now = T + n
        fire(c, "PARTY_INVITE_REQUEST", KEY.encode())
    assert c.book is not None
    assert len(c.book["whispers"]) == MAX_WHISPERS
    assert c.book["whispers"][0]["text"] == b"line 3"
    assert len(c.book["invites"]) == MAX_INVITES and c.book["invites"][0]["at"] == T + 2


def test_m22_12_at_most_eight_items_of_a_line_are_kept() -> None:
    c = _on("trade")
    links = b" ".join(b"|Hitem:%d::|h[Item %d]|h" % (n, n) for n in range(1, 12))
    fire(c, "CHAT_MSG_CHANNEL", *_channel(b"WTS " + links))
    assert c.book is not None
    (entry,) = c.book["trades"]
    assert [i["id"] for i in entry["items"]] == list(range(1, 9))


# ─── 3. the two halves together ─────────────────────────────────────────────


def _lua(value: Any) -> Any:
    """A model value as the game saves it: bytes as UTF-8 text."""
    if isinstance(value, bytes):
        return value.decode("utf-8")
    if isinstance(value, dict):
        return {k: _lua(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_lua(v) for v in value]
    return value


def test_m22_12_a_book_the_addon_fills_reads_back_at_the_desk() -> None:
    c = _on("whispers", "invites", "trade")
    fire(c, "CHAT_MSG_WHISPER", *_whisper(b"want to duel?"))
    fire(c, "PARTY_INVITE_REQUEST", OTHER.encode(), 0, 0, 0, 0, 0, GUID.encode())
    fire(c, "CHAT_MSG_CHANNEL", *_channel(b"WTS " + LINK + b" 5g 50s"))
    assert c.book is not None
    held = {
        k: _lua(v) for k, v in c.book.items() if k not in ("schema", "on", "players", "current")
    }
    data = build_book({}, schema=4, **held)
    read = crewbook.parse_book(data)
    assert read.chat is not None and read.chat.unread == 0
    assert read.chat.reads == crewchat.CrewReads(whispers=True, invites=True, trade=True)
    (w,) = read.chat.whispers
    assert (w.at, w.dir, w.who, w.text, w.guid) == (T, "in", KEY, "want to duel?", GUID)
    (i,) = read.chat.invites
    assert (i.who, i.guid) == (OTHER, GUID)
    (t,) = read.chat.trades
    assert t.text == "WTS [Invented Dust] 5g 50s" and t.times == 1
    (asked,) = crewchat.asked(t.text, t.items)
    assert (asked.item_id, asked.copper, asked.written) == (2091, 55_000, "5g 50s")
