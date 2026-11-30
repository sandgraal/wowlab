"""The Crew tab's held sync (M22-07): when `crew list` says the sync is
held, a panel offers `crew sync`'s plan, then Confirm with the server's
token, and the list is read again after.

CONSTRUCTED INPUT: every crew book is built at run time by
`parser/_crew_build.py` inside a copy of the captured install
`fixtures/macos-70888/` in `tmp_path` (the invented keys only); the book is
held by replacing it with one that started at another time (another book,
as a new crew book after the old was lost). The server runs the real CLI
through the shim of `test_ui_confirm_writes.py`, and the page is driven
under Node with the stand-in DOM of `test_ui_crew.py`. Nothing reads or
writes a real install.
"""

# ruff: noqa: F811 - `crew_at` is test_ui_crew's fixture, imported and requested by name

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest
import test_ui_crew as crew_tab
from test_ui_confirm import _confirm, _plan, _token
from test_ui_crew import LIST, Crew, _bodies, crew_at  # noqa: F401 - the fixture

from wowlab_core import cli, ui

sys.path.insert(0, str(Path(__file__).resolve().parent / "parser"))

from _crew_build import KEY_A, KEY_B, T0, book, player

SYNC = ("crew", "sync")
_TEMPLATES = Path(ui.__file__).resolve().parent / "templates"

_STEPS = r"""
      } else if (step.crew_held !== undefined) {
        const t = (id) => ids[id].textContent;
        out.steps.push({ held: { hidden: ids["crew-held"].hidden, words: t("crew-held-words"),
          status: t("crew-held-status"), boxHidden: ids["crew-held-box"].hidden, plan: t("crew-held-lines"),
          note: t("crew-held-note"), buttonHidden: ids["crew-held-confirm"].hidden,
          button: t("crew-held-confirm"), said: t("crew-held-said") }, crewStatus: t("crew-status") });
"""


def _harness() -> str:
    text = _CREW_HARNESS()
    assert text.count(crew_tab._ANCHOR) == 1
    return text.replace(crew_tab._ANCHOR, _STEPS.lstrip("\n") + crew_tab._ANCHOR, 1)


_CREW_HARNESS = crew_tab._harness


@pytest.fixture
def held_drive(monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.setattr(crew_tab, "_harness", _harness)
    return crew_tab._drive


_FIRST = book({KEY_A: player()})
_OTHER = book({KEY_A: player(), KEY_B: player()}, started=T0 + 86_400)


def _held(crew: Crew) -> None:
    """Synced once through the server, then another book in its place: the
    next sync is held (constructed)."""
    first = crew.report(LIST, {})
    assert first["sync"]["state"] == "synced", first
    data = crew.live.read_bytes()
    assert data.count(_FIRST) == 1
    crew.live.write_bytes(data.replace(_FIRST, _OTHER))
    again = crew.report(LIST, {})
    assert again["sync"]["state"] == "held", again


def test_a_held_sync_plans_then_confirms_with_its_pin_constructed(crew_at: Any) -> None:
    crew = crew_at(_FIRST)
    _held(crew)
    plan = _plan(crew.server, SYNC, {})
    assert plan["exit_code"] == 1, plan["stderr"]
    token = _token(plan)
    assert token is not None, plan["stderr"]
    shown = json.loads(plan["stdout"])
    fields = cli.EXPECT_FIELDS[SYNC]
    pin = ":".join(shown[f] for f in fields)
    assert f"--expect {pin}:" in plan["confirm"]["note"]
    assert ui._PIN_CHECKS[fields] in plan["confirm"]["note"]
    assert any(
        line.startswith("A sync would add 1 player") for line in plan["confirm"]["plan_lines"]
    )
    status, done = _confirm(crew.server, SYNC, token, {})
    assert status == 200 and done["exit_code"] == 0, done["stderr"]
    confirmed = crew.argvs()[-1]
    assert confirmed.count("--yes") == 1 and f"--expect={pin}" in confirmed
    assert json.loads(done["stdout"])["sync"]["state"] == "synced"
    # It writes only wowlab's crew database: no journal record, no undo hint.
    assert done["confirm"]["note"] is None
    assert crew.report(LIST, {})["sync"]["state"] in ("unchanged", "synced")


def test_the_crew_tab_shows_the_held_panel_and_syncs_constructed(
    crew_at: Any, held_drive: Any, tmp_path: Path
) -> None:
    crew = crew_at(_FIRST)
    _held(crew)
    steps: list[dict[str, Any]] = [
        {"crew_tab": True},
        {"crew_held": True},
        {"crew_click": "crew-held-plan"},
        {"crew_held": True},
        {"crew_click": "crew-held-confirm"},
        {"crew_held": True},
    ]
    out = held_drive(crew, tmp_path / "node", steps)
    _, shown, planned, plan_view, confirmed, after = out["steps"]
    assert shown["held"]["hidden"] is False
    assert shown["held"]["words"].startswith("The crew book was not synced")
    # The plan run: the command and the book's own account and flavor, no token.
    (body,) = _bodies(planned)
    assert body["command"] == list(SYNC) and "confirm" not in body
    assert set(body["params"]) <= {"account", "flavor"}
    assert plan_view["held"]["boxHidden"] is False and plan_view["held"]["buttonHidden"] is False
    assert "A sync would add 1 player" in plan_view["held"]["plan"]
    # Confirm: the same parameters with the server's token, then the list again.
    bodies = _bodies(confirmed)
    assert bodies[0]["command"] == list(SYNC) and isinstance(bodies[0].get("confirm"), str)
    assert bodies[0]["params"] == body["params"]
    assert [b["command"] for b in bodies[1:]] == [list(LIST)]
    assert after["held"]["hidden"] is True
    assert "Synced the crew book" in after["crewStatus"]


def test_the_page_runs_a_held_sync_only_through_the_step() -> None:
    """Labelled source scan: the page names the command in one constant and
    posts it only in its plan run and its confirmed run."""
    script = (_TEMPLATES / "page.js").read_text(encoding="utf-8")
    assert script.count('const SYNC = ["crew", "sync"];') == 1
    assert script.count("postRun({ command: SYNC, params: params })") == 1
    assert script.count("postRun({ command: SYNC, params: plan.params, confirm: plan.token })") == 1
    page = (_TEMPLATES / "page.html").read_text(encoding="utf-8")
    assert page.count('<section id="crew-held" ') == 1
    assert page.count('<button id="crew-held-plan" type="button">Show the plan</button>') == 1
