"""The first real schema-5 lab-addon capture (M24-06, closing M20-15).

The owner's session of 2026-11-30 on Forever 1.60.1.71139: two account and
nine character macros, both kinds on bars, keys on action buttons with
character-specific bindings on, no bar addon, in a guild, a crafted Brown
Linen Shirt worn; `/wowlab debug on`, `/reload`, a macro changed, an Arathi
Basin fought, a normal logout, a login and a logout. The two `WowLab.lua`
files the last logout wrote were captured through `scripts/lab_capture.py`
(index rows in `lab/core/tests/fixtures/README.md`). Each test pins one fact
`docs/LAB_PLAN.md` §13.1 settles from the capture (note of 2026-11-30).
Real fixtures only; nothing here is constructed.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from wowlab_core import crewbook, labaddon, luadata

pytestmark = pytest.mark.parser

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
ACCOUNT = FIXTURES / "macos-71139/forever/WTF/Account/LABACCOUNTA"
CHAR_FILE = ACCOUNT / "1/Sandgraal-Rizzen/SavedVariables/WowLab.lua"
ACCOUNT_FILE = ACCOUNT / "SavedVariables/WowLab.lua"

# The capture tool's invented GUIDs: the owner's (server 9999) and other
# players' (server 9998). No other player GUID may be in either file.
OWN_GUID = "Player-9999-00000001"
GUID_RE = re.compile(r"Player-(\d+)-[0-9A-F]{8}")
GUID_BYTES_RE = re.compile(rb"Player-(\d+)-[0-9A-Fa-f]+")


def _char() -> labaddon.CharDBV5:
    char = labaddon.read_char(CHAR_FILE)
    assert isinstance(char, labaddon.CharDBV5)
    return char


@pytest.mark.parametrize("path", [CHAR_FILE, ACCOUNT_FILE], ids=["character", "account"])
def test_round_trips_byte_for_byte(path: Path) -> None:
    data = path.read_bytes()
    assert luadata.serialize(luadata.parse(data)) == data


@pytest.mark.parametrize("path", [CHAR_FILE, ACCOUNT_FILE], ids=["character", "account"])
def test_only_invented_player_guids(path: Path) -> None:
    servers = {m.group(1) for m in GUID_BYTES_RE.finditer(path.read_bytes())}
    assert servers <= {b"9999", b"9998"}


def test_character_reads_as_schema_5_with_no_unknown_key() -> None:
    char = _char()
    assert labaddon.unknown_keys(char) == []
    assert char.client is not None and char.client.build == "71139"
    assert char.written_by == "logout"
    assert char.written_at == 1796097668
    assert char.debug is True
    assert char.announced == 5
    # Every view of the record reads it.
    assert labaddon.describe(char)
    assert labaddon.summary(char)


def test_account_reads_as_schema_5_and_the_crew_book_reads() -> None:
    account = labaddon.read_account(ACCOUNT_FILE)
    assert isinstance(account, labaddon.AccountDBV5)
    assert labaddon.unknown_keys(account) == []
    book = crewbook.read_book(ACCOUNT_FILE)
    assert book.state == "on"
    assert len(book.players) == 125
    assert not book.unread and not book.matches_unread
    # The M20-15 battleground is the last match recorded.
    last = book.matches[-1]
    assert (last.map, last.kind, last.won) == ("Arathi Basin", "bg", True)


def test_macro_indices_and_bodies() -> None:
    """Account macros are 1..n, character macros start at 121 (the client's
    `MacroConsts`), consecutive, and every body ends in a line break."""
    macros = _char().macros
    assert isinstance(macros, labaddon.Macros)
    assert (macros.account, macros.character) == (2, 9)
    assert macros.first_character_index == 121
    assert macros.account_slots_from == "MacroConsts"
    account = [m for m in macros.list_ if m.scope == "account"]
    character = [m for m in macros.list_ if m.scope == "character"]
    assert [m.index for m in account] == [1, 2]
    assert [m.index for m in character] == list(range(121, 130))
    # Within each scope the indices follow the names' order.
    for scope in (account, character):
        names = [m.name for m in scope]
        assert names == sorted(names, key=str.lower)
    assert all(m.body is not None and m.body.endswith("\n") for m in macros.list_)
    # The macro changed in the session, as the logout after it kept it.
    assert account[0].name == "Deletelater"
    assert account[0].body == "/say hello sucka!\n"
    # The longest is the "about 250 characters" macro of the setup.
    assert max(len(m.body or "") for m in macros.list_) == 250


def test_plain_macro_slot_id_is_its_index() -> None:
    char = _char()
    bars = char.actionbars
    macros = char.macros
    assert isinstance(bars, labaddon.ActionBarsV5) and isinstance(macros, labaddon.Macros)
    plain = [s for s in bars.slots if s.type == "macro" and s.sub_type is None]
    assert [(s.slot, s.id) for s in plain] == [(52, 1)]
    by_index = {m.index: m for m in macros.list_}
    assert by_index[1].scope == "account"
    assert not (by_index[1].body or "").startswith("#showtooltip")


def test_showtooltip_macro_slots_carry_the_shown_spell() -> None:
    """On 71139 a `#showtooltip` macro's slot has the subtype `spell` and
    the id of the spell the macro casts (named by the same file's
    spellbook)."""
    char = _char()
    bars, book = char.actionbars, char.spellbook
    assert isinstance(bars, labaddon.ActionBarsV5) and isinstance(book, labaddon.SpellbookV5)
    names = {i.spell_id: i.spell_name for i in book.list_ if i.spell_id is not None}
    shown = {
        s.slot: names.get(s.id or 0)
        for s in bars.slots
        if s.type == "macro" and s.sub_type is not None
    }
    assert {s.sub_type for s in bars.slots if s.type == "macro" and s.sub_type} == {"spell"}
    assert shown == {
        2: "Bane of Agony",
        10: "Will of the Forsaken",
        11: "Health Funnel",
        63: "Fear",
        64: "Shoot",
    }


def test_binding_list_holds_no_macro_spell_item_or_click_command() -> None:
    bindings = _char().bindings
    assert isinstance(bindings, labaddon.BindingsV5)
    assert bindings.commands == 310
    assert len(bindings.list_) == 109
    assert bindings.binding_set == 2
    assert bindings.commands_not_plain == 1
    assert labaddon.keyed_not_plain(bindings) == 0
    first_words = {b.command.split(" ", 1)[0] for b in bindings.list_}
    assert not first_words & {"MACRO", "SPELL", "ITEM", "CLICK"}
    # The keys the setup bound are on action buttons.
    keyed = {b.command: b.keys for b in bindings.list_}
    assert keyed["MULTIACTIONBAR1BUTTON1"] == ["Q"]
    assert keyed["MULTIACTIONBAR1BUTTON2"] == ["BUTTON3"]
    assert keyed["MULTIACTIONBAR1BUTTON3"] == ["E"]


def test_identity_guild_and_second_name() -> None:
    identity = _char().identity
    assert isinstance(identity, labaddon.IdentityV5)
    assert identity.guid == OWN_GUID
    assert identity.name == "Sandgraal"
    assert identity.guild == "Booty Bay Cartel"
    assert identity.realm is None and identity.realm_absent is not None
    assert identity.second_name == "Rizzen"
    assert identity.second_name_from == "full_name"


def test_gear_links_carry_the_crafters_guid() -> None:
    gear = _char().gear
    assert isinstance(gear, labaddon.GearV5)
    crafted = {s.slot: GUID_RE.search(s.link) for s in gear.slots}
    crafters = {slot: m.group(0) for slot, m in crafted.items() if m}
    # Brown Linen Shirt (slot 4) and two more the owner made; one by another player.
    assert crafters == {
        4: OWN_GUID,
        7: OWN_GUID,
        8: OWN_GUID,
        10: "Player-9998-00000001",
    }
    assert not any(s.crafter_removed for s in gear.slots)
