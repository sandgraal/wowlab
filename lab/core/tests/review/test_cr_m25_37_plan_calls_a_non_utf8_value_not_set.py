# Probe from review of m25/37-wow-as-code; reproduces `state plan` reporting a CVar the game has set (to bytes that are not UTF-8) as "not set"
"""Constructed (boundary, L8): a `Config.wtf` whose `foo` holds a byte that is
not UTF-8. `capture` leaves the value out and names it in `skipped`; `drift`
then compares the file's `foo` against a state with no `foo` at all and
reports `have=None`, which `DriftItem`'s contract defines as "the install
does not have the setting at all" and which `state plan` prints as
`game not set`. The game does have it. The positive control is the same
comparison with a UTF-8 value, which reports the value the game holds.
Nothing reads or writes a real install.
"""

from __future__ import annotations

from wowlab_core import desiredstate, wtfconfig


def _have(config: bytes) -> desiredstate.Capture:
    return desiredstate.capture(
        flavor="_flavor_",
        account="ACCOUNT",
        character="realm/Char",
        config=wtfconfig.parse_config(config),
        account_bindings=None,
        character_bindings=None,
        addons=None,
        account_macros=None,
        character_macros=None,
    )


WANT = desiredstate.DesiredState(
    flavor="_flavor_", account="ACCOUNT", character="realm/Char", cvars={"foo": "ab"}
)


def test_positive_control_a_utf8_value_is_reported_as_the_game_holds_it() -> None:
    found = desiredstate.drift(WANT, _have(b'SET foo "zz"\r\n').state)
    assert [(i.name, i.have) for i in found.items] == [("foo", "zz")]


def test_a_value_that_is_not_utf8_is_not_reported_as_not_set() -> None:
    taken = _have(b'SET foo "a\xffb"\r\n')
    assert [s.name for s in taken.skipped] == ["foo"]  # the game does set it
    found = desiredstate.drift(WANT, taken.state)
    # Expected: not reported as absent (have=None means "not set at all");
    # it should be left out of the comparison or named as unreadable.
    assert all(i.have is not None for i in found.items if i.name == "foo")
