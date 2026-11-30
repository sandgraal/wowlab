"""`WOWLAB_REQUIRE_BROWSER=1` turns a browser test's skip into a failure
(M23-14, ADR-0042).

CI installs Playwright and Chromium and sets the switch, so a browser test
that cannot run there is red, not quietly skipped. Here: the switch flips
`no_browser` from skip to fail and only the exact value `1` sets it; each
browser test gives up only through `no_browser`; and the CI step sets the
switch.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest
from _browser import REQUIRE_BROWSER, no_browser

TESTS = Path(__file__).resolve().parent
CI = TESTS.parents[2] / ".github" / "workflows" / "ci.yml"
BROWSER_TESTS = {
    "test_ui_contrast.py": "test_nothing_is_wider_than_a_320px_window",
    "test_ui_icon.py": "test_in_a_browser_the_page_loads_with_no_refused_request_and_no_console_error",
    "test_ui_local_exposure.py": "test_in_a_browser_the_link_a_reload_and_a_second_tab_work",
}


def test_without_the_switch_no_browser_skips(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(REQUIRE_BROWSER, raising=False)
    with pytest.raises(pytest.skip.Exception, match="no chromium"):
        no_browser("no chromium")


@pytest.mark.parametrize("value", ["", "0", "true", "yes", " 1"])
def test_only_the_value_1_sets_the_switch(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    monkeypatch.setenv(REQUIRE_BROWSER, value)
    with pytest.raises(pytest.skip.Exception):
        no_browser("no chromium")


def test_with_the_switch_no_browser_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(REQUIRE_BROWSER, "1")
    with pytest.raises(pytest.fail.Exception, match=r"WOWLAB_REQUIRE_BROWSER=1.*no chromium"):
        no_browser("no chromium")


@pytest.mark.parametrize("file_name", sorted(BROWSER_TESTS))
def test_each_browser_test_gives_up_only_through_no_browser(file_name: str) -> None:
    tree = ast.parse((TESTS / file_name).read_text(encoding="utf-8"))
    (func,) = [
        n
        for n in ast.walk(tree)
        if isinstance(n, ast.FunctionDef) and n.name == BROWSER_TESTS[file_name]
    ]
    calls = [n for n in ast.walk(func) if isinstance(n, ast.Call)]
    names = [ast.unparse(c.func) for c in calls]
    assert "pytest.skip" not in names
    assert "pytest.importorskip" not in names
    assert names.count("no_browser") >= 2  # node missing, and the script's own skip


def test_ci_sets_the_switch_where_it_installs_the_browser() -> None:
    text = CI.read_text(encoding="utf-8")
    install = text.index("- name: Install Playwright for Node and Chromium")
    step = text[install : text.index("\n      - name:", install + 1)]
    assert '            echo "WOWLAB_REQUIRE_BROWSER=1"\n          } >> "$GITHUB_ENV"' in step
    assert install < text.index("- name: pytest (parallel)")
