# Probe from review of m25/19-keybinds-tab; reproduces the Keybinds map drawing a key from the bindings file the character does not use, and dropping a real change as "no change"
"""Constructed (L8: a boundary state of real files, labelled).

The install is `test_ui_keybinds.py`'s: the captured launch-client tree
`fixtures/macos-70888/` with the real schema-5 record of
`fixtures/macos-71139/`, whose `binding_set` names the Character set, so
`binds coach` writes the character's `bindings-cache.wtf`. The one
constructed change: the account's `bindings-cache.wtf` (empty in the
capture) gains `bind W JUMP`, as it would for a player who bound W on the
account's set while this character keeps its own set, where W is the
default (the client writes only non-default bindings, as the captured
character file shows: W is not in it, and the record lists W on
MOVEFORWARD).

`char binds` then has two rows for W, both disagreeing: (W, JUMP) from the
account file and (W, MOVEFORWARD) from the record. `kbPrimary` takes "one
from a bindings file", any bindings file, so the map draws W as Jump, which
the character does not have in game, and binding W to JUMP (a real change
to the character's file) is dropped by `kbSetKey` as a change back to the
files.

Positive control: with the account file as captured (empty), W is drawn as
Move Forward and binding it to JUMP is a change in Your changes.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_cli_proposal_apply import ACCOUNT_BINDS
from test_ui_keybinds import Keys, _drive, keys  # noqa: F401  (the fixture)


def _bind_w_to_jump(k: Keys, tmp_path: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    steps = [
        {"kb_key": "W"},
        {"kb_set": "kb-command", "value": "JUMP"},
        {"kb_click": "kb-bind"},
    ]
    out = _drive(k, tmp_path / "node", steps)
    tab, _, _, bound = out["steps"]
    return tab, bound


def test_positive_control_w_is_move_forward_and_binding_jump_is_a_change(
    keys: Keys,  # noqa: F811
    tmp_path: Path,
) -> None:
    tab, bound = _bind_w_to_jump(keys, tmp_path)
    assert {k["key"]: k for k in tab["map"]}["W"]["what"] == "Move Forward"
    assert len(bound["changes"]) == 1, bound["changes"]


def test_constructed_account_file_binding_is_not_drawn_for_a_character_on_its_own_set(
    keys: Keys,  # noqa: F811
    tmp_path: Path,
) -> None:
    (keys.flavor / ACCOUNT_BINDS).write_bytes(b"bind W JUMP\r\n")
    tab, bound = _bind_w_to_jump(keys, tmp_path)
    # The character uses its own set (the record's binding_set), where W is
    # the default Move Forward: the map should not say Jump.
    assert {k["key"]: k for k in tab["map"]}["W"]["what"] == "Move Forward"
    # Binding W to JUMP changes the character's file: it must not be dropped.
    assert len(bound["changes"]) == 1, bound["changes"]
