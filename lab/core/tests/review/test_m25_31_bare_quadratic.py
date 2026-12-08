# Probe from review of m25/31-spellbook; reproduces `_bare`'s suffix regex taking quadratic time on a long run of spaces
"""`_cmd_charspells._SUFFIX` (`\\s*\\([^()]*\\)\\s*$`, used with `search`)
restarts at every space of a run that is not followed by `(`, so a name
with a long run of spaces inside costs time quadratic in its length. The
name reaches `_bare` from a `SPELL <name>` binding command in a bindings
file and from macro bodies. Measured on the branch: a 60,000-byte
`bind F1 SPELL a<spaces>b` line in a constructed bindings-cache.wtf made
`wowlab char spells` take 11.3 s where `char binds` on the same tree took
1.8 s; 200,000 spaces take over a minute in `_bare` alone.

Constructed, hostile input (L8). Run in a child process with a timeout so
the probe cannot hang the suite.
"""

from __future__ import annotations

import subprocess
import sys

from wowlab_core.cli._cmd_charspells import _bare

_CHILD = (
    "from wowlab_core.cli._cmd_charspells import _bare\n"
    "name = 'a' + ' ' * 200_000 + 'b'\n"
    "assert _bare(name) == name\n"
)


def test_positive_control_the_suffix_still_comes_off() -> None:
    assert _bare("Shadow Bolt(Rank 4)") == "shadow bolt"
    assert _bare("  Fireball (Rank 3)  ") == "fireball"
    assert _bare("Fire(ball") == "fire(ball"


def test_a_long_run_of_spaces_is_linear_constructed() -> None:
    try:
        done = subprocess.run(
            [sys.executable, "-c", _CHILD], capture_output=True, text=True, timeout=10, check=False
        )
    except subprocess.TimeoutExpired:
        raise AssertionError(
            "_bare took over 10 s on a 200,000-space name (quadratic suffix regex)"
        ) from None
    assert done.returncode == 0, done.stderr
