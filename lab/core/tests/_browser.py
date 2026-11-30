"""The browser tests' one way to give up (M23-14, ADR-0042).

A browser test runs its own Node script, which loads Playwright and launches
Chromium. Where either is missing it skips, so the suite still runs on a
machine without them. CI installs both and sets `WOWLAB_REQUIRE_BROWSER=1`;
there, every reason a browser test would skip (no `node`, no Playwright, a
Chromium that does not launch) fails it instead, so the browser tests cannot
go quiet in CI.
"""

from __future__ import annotations

import os
from typing import NoReturn

import pytest

REQUIRE_BROWSER = "WOWLAB_REQUIRE_BROWSER"


def browser_required() -> bool:
    return os.environ.get(REQUIRE_BROWSER, "") == "1"


def no_browser(reason: str) -> NoReturn:
    """Skip with `reason`, or fail with it when the browser is required."""
    if browser_required():
        pytest.fail(f"{REQUIRE_BROWSER}=1 but the browser test cannot run: {reason}")
    pytest.skip(reason)
