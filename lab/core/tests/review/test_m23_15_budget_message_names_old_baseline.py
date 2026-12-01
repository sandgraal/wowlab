# Probe from review of m23/15-wave-review; reproduces the shell budget's failure message still calling the moved baseline "pre-M23" at 443aafff.
"""M23-15 moved `BASE_CSS_BYTES` and `BASE_JS_BYTES` to the two files' sizes
at d3fa8125 (after M23), but `budget_words` still prints "its pre-M23 size
of ... (443aafff)". A failure would then report d3fa8125's size under
443aafff's name. Constructed input: the function is fed numbers only.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_ui_shell_budget as budget


def test_positive_control_the_message_names_the_base_it_was_given() -> None:
    words = budget.budget_words("page.js", budget.BASE_JS_BYTES + 1, budget.BASE_JS_BYTES, 20_000)
    assert f"{budget.BASE_JS_BYTES:,} bytes" in words


def test_the_message_does_not_name_the_old_baseline() -> None:
    words = budget.budget_words("page.js", budget.BASE_JS_BYTES + 1, budget.BASE_JS_BYTES, 20_000)
    assert "443aafff" not in words, words
    assert "pre-M23" not in words, words
