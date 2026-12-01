# Probe from review of m25/17-proposal-validator; reproduces key chords the client never writes (repeated or reordered modifiers) being accepted, and one chord in two spellings escaping the conflict rule
"""LAB_PLAN §16.5 F3: a proposal is validated against "the key names the
client accepts". Every real capture writes modifiers once each, in the order
ALT, CTRL, SHIFT (`CTRL-SHIFT-PAGEDOWN`, never `SHIFT-CTRL-`). `_key_problem`
strips any modifier prefix any number of times, in any order, so
`ALT-ALT-X` passes, and `ALT-CTRL-X` beside `CTRL-ALT-X` (one chord) is
planned twice with no `conflict`.

Constructed keys (boundary input); the commands are a constructed record's.
Positive control: the canonical chord alone is accepted.
"""

from __future__ import annotations

from wowlab_core import proposal

CHARACTER = proposal.Character(
    name="A-B", binding_commands=frozenset({"JUMP", "SITORSTAND"}), spells=frozenset()
)


def _doc(*binds: tuple[str, str]) -> bytes:
    out = 'character = "A-B"\n'
    for key, command in binds:
        out += f'\n[[change]]\nop = "bind"\nkey = "{key}"\ncommand = "{command}"\n'
    return out.encode()


def test_control_a_canonical_chord_is_accepted_constructed() -> None:
    assert proposal.validate(_doc(("ALT-CTRL-X", "JUMP")), CHARACTER).ok


def test_a_repeated_modifier_is_refused_as_key_constructed() -> None:
    for key in ("ALT-ALT-X", "SHIFT-SHIFT-SHIFT-X", "CTRL-ALT-SHIFT-ALT-X"):
        verdict = proposal.validate(_doc((key, "JUMP")), CHARACTER)
        assert not verdict.ok, key
        assert "key" in {r.rule for r in verdict.reasons}, key


def test_one_chord_in_two_modifier_orders_is_refused_constructed() -> None:
    verdict = proposal.validate(
        _doc(("ALT-CTRL-X", "JUMP"), ("CTRL-ALT-X", "SITORSTAND")), CHARACTER
    )
    assert not verdict.ok
    assert {r.rule for r in verdict.reasons} & {"conflict", "key"}
