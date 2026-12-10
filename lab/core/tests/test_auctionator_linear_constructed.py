"""`auctionator.read_database` stays linear in the number of realms
(M25-35, security re-check S3).

CONSTRUCTED INPUT (owner decision 2026-12-08, L8 exception for the
Auctionator reader): a price database of 20,000 empty realms, built as the
parsed values `read_database` takes, so only the reader is timed. Keeping
the rows against `MAX_ROWS` by re-summing every realm read so far made this
quadratic (40,000 empty realms took 33 s in the review). CPU time
(`time.process_time`), so the file is in conftest's SERIAL_FILES.
"""

from __future__ import annotations

import time

from wowlab_core import auctionator

REALMS = 20_000
BUDGET_S = 2.0


def test_many_empty_realms_read_in_linear_time_constructed() -> None:
    table: dict[str, object] = {"__dbversion": 8}
    table.update({f"Inventa{i}": {} for i in range(REALMS)})
    values: dict[str, object] = {auctionator.DATABASE_VARIABLE: table}
    start = time.process_time()
    db = auctionator.read_database(values)
    spent = time.process_time() - start
    assert len(db.realms) == REALMS
    assert all(r.rows == () for r in db.realms)
    assert spent < BUDGET_S, f"{spent:.2f} s of CPU for {REALMS} empty realms"
