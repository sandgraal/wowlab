"""The sentence of ADR-0036 term 2 is one sentence in four places
(docs/LAB_PLAN.md §20.5, §21.4; M20-01): `cli.CREW_BOOK_SENTENCE` (what
`wowlab crew --help` says), `TERMS` in the addon's `Crew.lua` (the notice
printed when the book is turned on), the quote in §20.5 and the quote in
the addon README. From M20-01 it names wowlab's own crew database as a
place records are kept.
"""

from __future__ import annotations

import re
from pathlib import Path

from wowlab_core import cli

REPO = Path(__file__).resolve().parents[2]
CREW_LUA = REPO / "lab" / "addon" / "WowLab" / "Crew.lua"
README = REPO / "lab" / "addon" / "README.md"
PLAN = REPO / "docs" / "LAB_PLAN.md"


def _flat(text: str) -> str:
    return " ".join(text.split())


def _lua_terms() -> str:
    """`local TERMS = "…" .. "…"`: the string literals joined."""
    source = CREW_LUA.read_text(encoding="utf-8")
    start = source.index("local TERMS = ")
    end = source.index("\nlocal ", start + 1)
    parts = re.findall(r'"((?:[^"\\]|\\.)*)"', source[start:end])
    assert parts and not any("\\" in p for p in parts)
    return "".join(parts)


def _quoted_after(path: Path, lead: str) -> str:
    text = path.read_text(encoding="utf-8")
    start = text.index(lead) + len(lead)
    return text[start : text.index('"', start)]


def test_the_term_2_sentence_is_the_same_in_all_four_places() -> None:
    want = _flat(cli.CREW_BOOK_SENTENCE)
    assert _flat(_lua_terms()) == want
    assert _flat(_quoted_after(PLAN, 'The sentence of term 2: "')) == want
    assert _flat(_quoted_after(README, 'either way it prints what the book keeps: "')) == want


def test_the_sentence_names_wowlabs_own_database() -> None:
    assert "in wowlab's own crew database on this computer" in _flat(cli.CREW_BOOK_SENTENCE)


def test_the_sentence_names_the_chat_switches() -> None:
    # M22-12 fix round 1: the chat the book keeps, each switch off until turned on.
    assert (
        "With its chat switches on in game, each off until you turn it on (/wowlab crew "
        "whispers on, invites on, trade on), it also keeps the whispers you get and send, the "
        "group invites you get and the Trade-channel lines that link an item, each with the "
        "time, the other player's name and the game's ID for the character, and what was said."
    ) in _flat(cli.CREW_BOOK_SENTENCE)


def test_the_sentence_names_what_is_kept_of_spys_data() -> None:
    # M22-02: the crew database also keeps what the Spy addon saved, while the book is on.
    assert (
        "While the book is on, that database also keeps what the Spy addon saved for your "
        "characters" in _flat(cli.CREW_BOOK_SENTENCE)
    )


def test_the_sentence_names_the_backup_sync_not_nothing_sent() -> None:
    # M22-12 fix round 2 (domain review): as the chat notices say it; the
    # CurseForge app's sync may copy the file, so "nothing is sent" is not said.
    flat = _flat(cli.CREW_BOOK_SENTENCE)
    assert (
        "WowLab and wowlab send nothing; an app that backs up SavedVariables (the CurseForge "
        "app's addon sync, if it is on) copies this file with the rest."
    ) in flat
    assert "Nothing is sent anywhere" not in flat
