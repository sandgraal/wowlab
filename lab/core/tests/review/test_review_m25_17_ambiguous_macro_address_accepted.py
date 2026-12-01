# Probe from review of m25/17-proposal-validator; reproduces a `macro set` on a scope and id two macros share being accepted, not refused as ambiguous
"""LAB_PLAN §16.5 F3, note of 2026-12-01: "`macro set` and `macro remove`
address a macro by scope and its `VER` line's id, never by name; an
ambiguous or unknown address is refused." `proposal._Book` keys the
character's macros by `(scope, id)` in a dict, so when two macros share one
the last silently wins and the change is planned against it.

Constructed (hostile boundary input): a macros file holding the same id
twice. The positive control is the same proposal against a file where the
id is unique, which is accepted.
"""

from __future__ import annotations

from wowlab_core import macrocheck, proposal, wtfconfig

FILE = "WTF/Account/X/1/A-B/macros-cache.txt"
ID = "0000000000000005"


def _macros(raw: bytes) -> tuple[macrocheck.SourceMacro, ...]:
    return tuple(
        macrocheck.SourceMacro(scope="character", file=FILE, macro=m)
        for m in wtfconfig.parse_macros(raw).macros
    )


def _verdict(raw: bytes, op: str) -> proposal.Verdict:
    character = proposal.Character(
        name="A-B", binding_commands=frozenset(), spells=frozenset(), macros=_macros(raw)
    )
    body = 'body = "/dance"\n' if op == "macro set" else ""
    doc = f'character = "A-B"\n\n[[change]]\nop = "{op}"\nscope = "character"\nid = "{ID}"\n{body}'
    return proposal.validate(doc.encode(), character)


UNIQUE = f'VER 3 {ID} "a" "1"\r\n/dance\r\nEND\r\n'.encode()
SHARED = UNIQUE + f'VER 3 {ID} "b" "1"\r\n/kneel\r\nEND\r\n'.encode()


def test_control_a_unique_address_is_accepted_constructed() -> None:
    for op in ("macro set", "macro remove"):
        assert _verdict(UNIQUE, op).ok


def test_an_address_two_macros_share_is_refused_constructed() -> None:
    for op in ("macro set", "macro remove"):
        verdict = _verdict(SHARED, op)
        assert not verdict.ok, (op, verdict.changes)
        assert {r.rule for r in verdict.reasons} & {"macro-missing", "macro-address", "conflict"}
