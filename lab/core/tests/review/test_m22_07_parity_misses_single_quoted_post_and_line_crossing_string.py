# Probe from review of m22/07-ui-parity; reproduces the parity check missing a single-quoted post to /api/run, and a run hidden by a string read across a line end.
"""Second round of `scripts/gen_ui_parity.py` (`_call_problems`,
`code_only`). Two runs the page could make that no check sees, each with
its positive control (constructed: the shipped `page.js` with one line
added before `undoLastChange`):

- `DIRECT_RUNS` counts posts to `/api/run` by the text `"/api/run"`, so the
  same post written `'/api/run'` is not counted.
- `code_only` reads a `"` or `'` string up to its closing quote across line
  ends, which JavaScript never does. After a regular expression it takes for
  a division (`if (ok) /"/.test(s)`), the quotes pair up wrongly from there
  on, a `//` inside a real string is taken for a comment, and the code after
  it on that line, a run included, is blanked.

Nothing reads or writes an install.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[4]
SCRIPT = ROOT / "scripts" / "gen_ui_parity.py"
UNDO = "  function undoLastChange() {\n"
RUN = 'const extra = () => runJson(["snap", "verify"], {});'


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("gen_ui_parity_m22_07_probe2", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


gen = _load()


def _found(line: str) -> list[str]:
    shipped = gen.Page.shipped()
    js = shipped.js.replace(UNDO, line + UNDO)
    assert js != shipped.js
    result: list[str] = gen.problems(gen.root_command(), gen.Page(shipped.html, js))
    return result


@pytest.mark.parametrize(
    "line",
    [
        f"  {RUN}\n",
        f'  const u = "see https://x"; {RUN}\n',
        '  const extra = () => fetch(api("/api/run"), { method: "POST" });\n',
    ],
)
def test_positive_control_each_run_is_seen_constructed(line: str) -> None:
    assert _found(line)


def test_a_single_quoted_post_to_api_run_is_seen_constructed() -> None:
    assert _found("  const extra = () => fetch(api('/api/run'), { method: 'POST' });\n"), (
        "a post to /api/run outside DIRECT_RUNS passed because it was written in single quotes"
    )


def test_a_string_does_not_cross_a_line_end_constructed() -> None:
    assert _found(f'  if (ok) /"/.test(s);\n  const u = "see https://x"; {RUN}\n'), (
        "a run after a string holding // was blanked as a comment"
    )
