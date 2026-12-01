"""`macros check` judges a schema-5 record whose macro slots have a subtype (M25-28).

The M24-06 capture (Forever 1.60.1.71139, 2026-11-30) has six macro slots:
one with no subtype (slot 52, the account macro at index 1) and five with
the subtype `spell`, whose id is the spell the macro shows now, not its
index (`docs/LAB_PLAN.md` §13.1, note of 2026-11-30). Before M25-28 any
subtyped slot made the stored-macro join give up. Now those slots are set
aside: a macro on no index slot whose body names a spell one of them shows
is "cannot judge"; one that names none of those spells is a finding.

The record is the real capture. The run's `macros-cache.txt` was not
committed, so the cache macros are built from the record's own stored
macros (name and body as the record keeps them): the cache side is
CONSTRUCTED from the real record. The `constructed_*` tests change the
real record's slots or spellbook, and say how.
"""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

from wowlab_core import labaddon, luadata, macrocheck, wtfconfig

FIXTURES = Path(__file__).resolve().parent / "fixtures"
CHAR_FILE = (
    FIXTURES
    / "macos-71139/forever/WTF/Account/LABACCOUNTA/1/Sandgraal-Rizzen/SavedVariables/WowLab.lua"
)
RULE = "not-on-action-bar"


def _raw() -> dict[str, Any]:
    raw = luadata.parse(CHAR_FILE.read_bytes()).to_python()["WowLabCharDB"]  # type: ignore[index]
    assert isinstance(raw, dict)
    return copy.deepcopy(raw)


def _load(raw: dict[str, Any]) -> labaddon.CharDBV5:
    char = labaddon.load_char(raw)
    assert isinstance(char, labaddon.CharDBV5)
    return char


def _cache(char: labaddon.CharDBV5) -> list[macrocheck.SourceMacro]:
    """The record's stored macros written back as one macros-cache.txt."""
    assert isinstance(char.macros, labaddon.Macros)
    lines: list[bytes] = []
    for i, m in enumerate(char.macros.list_, start=1):
        lines.append(b'VER 3 %016X "%s" "134400"' % (i, m.name.encode()))
        lines += [x.encode() for x in (m.body or "").rstrip("\n").split("\n")]
        lines.append(b"END")
    doc = wtfconfig.parse_macros(b"\r\n".join(lines) + b"\r\n")
    return [macrocheck.SourceMacro(scope="account", file="x", macro=m) for m in doc.macros]


def _check(char: labaddon.CharDBV5) -> macrocheck.CheckResult:
    return macrocheck.check(_cache(char), char, character="Sandgraal")


def _found(result: macrocheck.CheckResult) -> list[str]:
    return sorted(f.name for f in result.findings if f.rule == RULE)


def _unjudged(result: macrocheck.CheckResult) -> list[macrocheck.CannotJudge]:
    return [c for c in result.cannot_judge if c.rule == RULE]


def test_capture_has_five_subtyped_macro_slots() -> None:
    """The precondition: the record the owner's data gives."""
    char = _load(_raw())
    assert isinstance(char.actionbars, labaddon.ActionBars)
    slots = [s for s in char.actionbars.slots if s.type == "macro"]
    assert [(s.slot, s.sub_type) for s in slots if s.sub_type is not None] == [
        (2, "spell"),
        (10, "spell"),
        (11, "spell"),
        (63, "spell"),
        (64, "spell"),
    ]
    assert [(s.slot, s.id) for s in slots if s.sub_type is None] == [(52, 1)]


def test_capture_is_judged_with_subtyped_slots_set_aside() -> None:
    result = _check(_load(_raw()))
    # The four macros that name none of the five shown spells are on no bar.
    assert _found(result) == ["Corruption", "GEMS:test", "Immolate", "Shadow Bolt"]
    detail = next(f.detail for f in result.findings if f.name == "Immolate")
    assert detail == (
        "on none of Sandgraal's action bars (slots 1 to 180) (macro 127 in the lab-addon's "
        "record); its body names none of the spells the macro slots that keep a spell show "
        "(Bane of Agony, Fear, Health Funnel, Shoot, Will of the Forsaken), so it is taken to be "
        "on none of those [verify]"
    )
    # The six that name one may be in a subtyped slot; each says which.
    judged = {c.name: c.reason for c in _unjudged(result)}
    assert sorted(judged) == [
        "1Button",
        "All Pet",
        "Bane of Agony",
        "Fear",
        "Forsaken Cocoon",
        "Shoot",
    ]
    assert all(c.macro is not None for c in _unjudged(result))
    assert (
        "but slot 2 shows Bane of Agony and slot 64 shows Shoot, which its body names"
        in judged["1Button"]
    )
    assert "but slot 63 shows Fear, which its body names" in judged["Fear"]
    assert judged["Forsaken Cocoon"].endswith(
        "a macro slot that shows a spell keeps the spell's id, not the macro's index, so "
        "whether this macro is the one there cannot be told"
    )
    # Deletelater (index 1) is on slot 52: neither a finding nor unjudged.
    assert "Deletelater" not in judged
    # Four on no bar, and six candidates for five slots: at least one more.
    assert result.on_no_bar_at_least == 5


def test_constructed_item_subtype_slot_sets_every_unplaced_macro_aside() -> None:
    """CONSTRUCTED: slot 63's subtype changed to `item`. An item cannot be
    named, so no macro on no index slot is a finding."""
    raw = _raw()
    for s in raw["actionbars"]["slots"]:
        if s["slot"] == 63:
            s["sub_type"] = "item"
    result = _check(_load(raw))
    assert _found(result) == []
    reasons = [c.reason for c in _unjudged(result)]
    assert reasons == [
        "10 macro(s) are on no slot of Sandgraal's action bars (slots 1 to 180) that holds a "
        "macro's index, and slot 63 keeps an item, or a spell the spellbook record does not "
        "name, so whether those macros are there cannot be told"
    ]
    assert result.on_no_bar_at_least == 5  # ten macros, five set-aside slots


def test_constructed_spell_the_spellbook_does_not_name_sets_every_macro_aside() -> None:
    """CONSTRUCTED: slot 2 shows spell id 1 instead of 6217, which the
    capture's spellbook does not hold."""
    raw = _raw()
    for s in raw["actionbars"]["slots"]:
        if s["slot"] == 2:
            s["id"] = 1
    result = _check(_load(raw))
    assert _found(result) == []
    assert [c.macro for c in _unjudged(result)] == [None]
    assert (
        "slot 2 keeps an item, or a spell the spellbook record does not name"
        in _unjudged(result)[0].reason
    )


def test_constructed_incomplete_spellbook_still_names_the_spells_it_holds() -> None:
    """CONSTRUCTED: the spellbook's probes say a call raised. The spellbook
    rule cannot judge, but the five shown spells are still named by the ids
    the record holds, so the judgement is the capture's."""
    raw = _raw()
    probe = raw["spellbook"]["probes"][0]
    probe["errors"], probe["answered"] = 1, probe["answered"] - 1
    result = _check(_load(raw))
    assert "spell-not-in-spellbook" in [c.rule for c in result.cannot_judge]
    assert _found(result) == ["Corruption", "GEMS:test", "Immolate", "Shadow Bolt"]
    assert len(_unjudged(result)) == 6


def test_constructed_no_spellbook_record_sets_every_macro_aside() -> None:
    """CONSTRUCTED: the spellbook section replaced by an absent marker."""
    raw = _raw()
    raw["spellbook"] = {"absent": "constructed: no spellbook", "events_unregistered": {}}
    result = _check(_load(raw))
    assert _found(result) == []
    assert [c.reason for c in _unjudged(result)] == [
        "10 macro(s) are on no slot of Sandgraal's action bars (slots 1 to 180) that holds a "
        "macro's index, and slots 2, 10, 11, 63, 64 keep the spell or item its macro shows, and "
        "there is no spellbook record to name it, so whether those macros are there cannot be "
        "told"
    ]


def test_constructed_without_subtyped_slots_judges_every_macro() -> None:
    """CONSTRUCTED: the five subtyped slots taken out; the M20-13 judgement
    is unchanged, so every macro but Deletelater is on no bar."""
    raw = _raw()
    raw["actionbars"]["slots"] = [
        s for s in raw["actionbars"]["slots"] if not (s["type"] == "macro" and "sub_type" in s)
    ]
    result = _check(_load(raw))
    assert len(_found(result)) == 10
    assert "Deletelater" not in _found(result)
    assert _unjudged(result) == []
    assert result.on_no_bar_at_least == 10
    assert all(
        f.detail.endswith("in the lab-addon's record)") for f in result.findings if f.rule == RULE
    )


def test_constructed_stale_cache_macro_is_still_unmatched() -> None:
    """CONSTRUCTED: a cache macro the record does not hold stays "cannot
    judge" as before, beside the set-aside slots."""
    char = _load(_raw())
    cache = _cache(char)
    doc = wtfconfig.parse_macros(b'VER 3 00000000000000FF "Gone" "134400"\r\n/wave\r\nEND\r\n')
    cache.append(macrocheck.SourceMacro(scope="account", file="x", macro=doc.macros[0]))
    result = macrocheck.check(cache, char, character="Sandgraal")
    assert _found(result) == ["Corruption", "GEMS:test", "Immolate", "Shadow Bolt"]
    general = [c.reason for c in _unjudged(result) if c.macro is None]
    assert general == [
        "1 macro(s) match no macro in the lab-addon's record by name and body: the file and "
        "the record were written at different times"
    ]
