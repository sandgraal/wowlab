# Probe from review of m25/44-keybinds-extras; reproduces two fixes of one button, both bad keys, that followed leave it on two keys
"""Follow-up to test_m25_44_fix_makes_a_duplicate.py, at 5730158a. A button
whose only keys are SHIFT-W (a modifier on a movement key) and CTRL-SHIFT-1
(two modifiers) has no key that is no finding, so `put_right` moves each:
SHIFT-W to BUTTON4 and CTRL-SHIFT-1 to BUTTON5. Following both leaves the
button on BUTTON4 and BUTTON5, a duplicate the coach then reports; and the
duplicate's own fix keeps SHIFT-W, itself a finding. One of the bad keys
should move and the other be unbound.

Constructed: the real schema-5 record of fixtures/macos-71139/ with
ACTIONBUTTON8's keys replaced. Nothing reads or writes a real install.
"""

from __future__ import annotations

import sys
from pathlib import Path

TESTS = Path(__file__).resolve().parents[1]
if str(TESTS) not in sys.path:
    sys.path.insert(0, str(TESTS))

from test_bindscoach_layout import RECORD_71139, _sole, _table  # noqa: E402

from wowlab_core import bindscoach, labaddon  # noqa: E402

BUTTON = "ACTIONBUTTON8"


def _record(tmp_path: Path, *keys: str) -> labaddon.CharDB:
    """The real record with `keys` as BUTTON's only keys (constructed)."""
    data = _sole(RECORD_71139.read_bytes(), BUTTON, keys[0])
    nl = b"\r\n" if b"\r\n" in data else b"\n"
    head = b'["command"] = "' + BUTTON.encode() + b'",' + nl + b'["keys"] = {' + nl
    for key in keys[1:]:
        data = data.replace(head, head + b'"' + key.encode() + b'",' + nl, 1)
    path = tmp_path / "rec" / "WowLab.lua"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return labaddon.read_char(path, root=tmp_path)


def _followed(tmp_path: Path, fixes: list[bindscoach.Fix | None]) -> bindscoach.CoachResult:
    keys = ["SHIFT-W", "CTRL-SHIFT-1"]
    for fix in fixes:
        assert fix is not None
        for c in fix.changes:
            if c.op == "unbind" and c.key in keys:
                keys.remove(c.key)
            elif c.op == "bind" and c.command == BUTTON:
                keys.append(c.key)
    assert keys
    return bindscoach.coach(None, _record(tmp_path / "b", *keys), _table())


def test_positive_control_one_bad_key_beside_a_good_one_is_unbound(tmp_path: Path) -> None:
    rec = _record(tmp_path / "a", "8", "CTRL-SHIFT-1")
    [o] = bindscoach.coach(None, rec, _table()).modifier_overload
    assert o.fix is not None and [c.op for c in o.fix.changes] == ["unbind"]


def test_two_bad_keys_followed_leave_no_duplicate(tmp_path: Path) -> None:
    got = bindscoach.coach(None, _record(tmp_path / "a", "SHIFT-W", "CTRL-SHIFT-1"), _table())
    [c] = got.movement_conflicts
    [o] = got.modifier_overload
    followed = _followed(tmp_path, [c.fix, o.fix])
    assert followed.duplicate_keys == [], [
        (d.command, [k.key for k in d.keys]) for d in followed.duplicate_keys
    ]
