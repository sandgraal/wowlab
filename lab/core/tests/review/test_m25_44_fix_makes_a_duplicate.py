# Probe from review of m25/44-keybinds-extras; reproduces a coach fix that, followed, makes a new finding
"""A button on two keys, one of them a finding (two modifiers, or a modifier
on a movement key), gets two fixes: the duplicate's ("keep 8 and unbind
CTRL-SHIFT-1") and the overload's ("move it to BUTTON4 and unbind
CTRL-SHIFT-1"). The second binds a new key to a button that keeps 8, so
following it leaves the button on two keys: the coach reports a duplicate it
just proposed. A fix is "the changes of a proposal that put it right"
(`bindscoach.Fix`, release notes); a move is needed only when the button has
no other key that is itself no finding.

Constructed: keys added to the real schema-5 record of fixtures/macos-71139/,
as test_bindscoach_layout.py does. Nothing reads or writes a real install.
"""

from __future__ import annotations

import sys
from pathlib import Path

TESTS = Path(__file__).resolve().parents[1]
if str(TESTS) not in sys.path:
    sys.path.insert(0, str(TESTS))

from test_bindscoach_layout import _record, _table  # noqa: E402

from wowlab_core import bindscoach  # noqa: E402


def _after(fix: bindscoach.Fix | None) -> list[tuple[str, str]]:
    """The keys a fix leaves on ACTIONBUTTON8, besides its own 8."""
    assert fix is not None
    unbound = {c.key for c in fix.changes if c.op == "unbind"}
    kept = [] if "CTRL-SHIFT-1" in unbound else [("ACTIONBUTTON8", "CTRL-SHIFT-1")]
    return kept + [
        ("ACTIONBUTTON8", c.key)
        for c in fix.changes
        if c.op == "bind" and c.command == "ACTIONBUTTON8"
    ]


def test_positive_control_the_duplicate_fix_leaves_no_finding(tmp_path: Path) -> None:
    rec = _record(tmp_path / "a", ("ACTIONBUTTON8", "CTRL-SHIFT-1"))
    got = bindscoach.coach(None, rec, _table())
    [d] = got.duplicate_keys
    followed = bindscoach.coach(None, _record(tmp_path / "b", *_after(d.fix)), _table())
    assert followed.duplicate_keys == [] and followed.modifier_overload == []


def test_the_overload_fix_followed_leaves_no_new_duplicate(tmp_path: Path) -> None:
    rec = _record(tmp_path / "a", ("ACTIONBUTTON8", "CTRL-SHIFT-1"))
    got = bindscoach.coach(None, rec, _table())
    [o] = got.modifier_overload
    followed = bindscoach.coach(None, _record(tmp_path / "b", *_after(o.fix)), _table())
    assert followed.modifier_overload == []
    assert followed.duplicate_keys == [], [
        (d.command, [k.key for k in d.keys]) for d in followed.duplicate_keys
    ]


def test_the_movement_fix_followed_leaves_no_new_duplicate(tmp_path: Path) -> None:
    """MULTIACTIONBAR1BUTTON1 is on Q in the real record; SHIFT-W added."""
    rec = _record(tmp_path / "a", ("MULTIACTIONBAR1BUTTON1", "SHIFT-W"))
    [c] = bindscoach.coach(None, rec, _table()).movement_conflicts
    assert c.fix is not None
    added = [
        ("MULTIACTIONBAR1BUTTON1", ch.key)
        for ch in c.fix.changes
        if ch.op == "bind" and ch.command == "MULTIACTIONBAR1BUTTON1"
    ]
    followed = bindscoach.coach(None, _record(tmp_path / "b", *added), _table())
    assert followed.movement_conflicts == []
    assert followed.duplicate_keys == [], [
        (d.command, [k.key for k in d.keys]) for d in followed.duplicate_keys
    ]
