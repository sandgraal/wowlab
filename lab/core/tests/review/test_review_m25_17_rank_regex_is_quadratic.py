# Probe from review of m25/17-proposal-validator; reproduces a long macro body line with an unclosed `(` making the spellbook rule's rank regex run in quadratic time
"""`_Book.knows_spell` retries a name through `_RANK`,
`(.*?)\\s*\\([^()]*\\)\\s*` with `fullmatch`. On a name of many spaces and an
unclosed `(` it backtracks over every split: the review measured 0.54 s CPU
at 20,000 spaces and 3.3 s at 50,000 (quadratic), and a 1 MiB proposal can
carry a line of nearly 1,000,000. The body is already over
`macrocheck.LENGTH_LIMIT` and refused for that; the line rules need not
take quadratic time to say more.

Timed by process CPU time with a wide margin (a linear fix takes
milliseconds; the current head takes about 13 s at this size). Constructed
hostile input. Positive control: the body is refused (`macro-length`).
"""

from __future__ import annotations

import json
import time

from wowlab_core import proposal

CHARACTER = proposal.Character(name="A-B", binding_commands=frozenset(), spells=frozenset({"a"}))
BODY = "/cast a" + " " * 100_000 + "(x"
DOC = (
    'character = "A-B"\n\n[[change]]\nop = "macro add"\nscope = "character"\n'
    f'name = "n"\nbody = {json.dumps(BODY)}\n'
).encode()


def test_long_unclosed_rank_line_is_refused_in_bounded_time_constructed() -> None:
    start = time.process_time()
    verdict = proposal.validate(DOC, CHARACTER)
    spent = time.process_time() - start
    assert not verdict.ok
    assert "macro-length" in {r.rule for r in verdict.reasons}
    assert spent < 2.0, f"{spent:.1f} s CPU for one {len(BODY)}-character line"
