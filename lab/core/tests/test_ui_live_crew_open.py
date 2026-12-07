"""Opening an opponent from the Live view's match card in the Crew tab
(M25-10), over the real Crew tab.

The page runs under Node with `test_ui_crew.py`'s harness: the stand-in DOM,
every crew run sent through the real server to the real CLI on a
CONSTRUCTED crew book (`parser/_crew_build.py`, as that file builds it). The
Live view's own two requests are answered here: `/api/live` with a watch,
and `live recap` with a CONSTRUCTED report whose match names `KEY_A`, in the
book and not rated. With the Crew list filtered to players rated good,
opening `KEY_A` from the card keeps their panel open; opening from the list
and filtering still closes it, as before. Nothing reads a real install.
"""

# ruff: noqa: F811 - `crew_at` is test_ui_crew's fixture, imported and requested by name

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Any

import test_ui_crew as crew_tab
from test_ui_crew import KEY_A, KEY_B, crew_at  # noqa: F401 - the fixture
from test_ui_explorer import _node, _page_ids

from wowlab_core import ui

_LIVE = r"""
const crewFetch = ctx.fetch;
ctx.fetch = async (url, opts) => {
  const body = opts && opts.body ? JSON.parse(opts.body) : null;
  if (String(url).includes("/api/live")) {
    const watch = { flavor_folder: "f", saved: { newest_ns: 1 }, log: null, cost_us: 1 };
    return { ok: true, status: 200, json: async () => ({ found: true, poll_seconds: 3600, watch: watch }) };
  }
  if (body && Array.isArray(body.command) && body.command[0] === "live") {
    const run = { exit_code: 0, stdout: JSON.stringify(scenario.live_report), stderr: "", timed_out: false, truncated: false };
    return { ok: true, status: 200, json: async () => run };
  }
  return crewFetch(url, opts);
};
"""

_STEPS = r"""
      } else if (step.live_tab !== undefined) {
        ids["sec-live"].fire("click"); await settle();
        for (let i = 0; i < 50; i++) await tick();
        out.steps.push({ live: ids["live-foes"].all().filter((e) => e.tagName === "button").map((e) => e.textContent) });
      } else if (step.live_open !== undefined) {
        const before = requests.length;
        const opens = ids["live-foes"].all().filter((e) => e.tagName === "button");
        if (!opens[step.live_open]) { out.steps.push({ missing: "live " + step.live_open }); continue; }
        opens[step.live_open].fire("click"); await settle();
        for (let i = 0; i < 50; i++) await tick();
        await settle();
        out.steps.push(Object.assign(crewView(), { newRequests: requests.slice(before) }));
"""


def _harness() -> str:
    text = crew_tab._harness()
    assert text.count(crew_tab._VIEW_ANCHOR) == 1 and text.count(crew_tab._ANCHOR) == 1
    text = text.replace(crew_tab._VIEW_ANCHOR, _LIVE + crew_tab._VIEW_ANCHOR, 1)
    return text.replace(crew_tab._ANCHOR, _STEPS.lstrip("\n") + crew_tab._ANCHOR, 1)


def _report() -> dict[str, Any]:
    facts = {
        "class_token": "MAGE",
        "race": None,
        "faced": 0,
        "faced_won": 0,
        "nemesis": False,
        "rival": False,
    }
    match = {
        "log": "WoWCombatLog-040126_021630.txt",
        "zone": "Invented Test Valley",
        "start": 100,
        "over": True,
        "arena": False,
        "killing_blows": 1,
        "deaths": 0,
        "result": "won",
        "result_from": "crew_book",
        "opponents": [
            {"key": KEY_A, "hits": 2, "killed_by_you": True, "killed_you": False, "crew": facts}
        ],
    }
    return {
        "lines": ["Match line."],
        "match": match,
        "session": None,
        "crew_book": "on",
        "crew_words": None,
        "result_words": "Result: won (from the crew book).",
    }


def _drive(crew: Any, folder: Path, steps: list[dict[str, Any]]) -> dict[str, Any]:
    folder.mkdir(parents=True, exist_ok=True)
    scenario = {
        "ids": _page_ids(),
        "sep": os.sep,
        "commands": {"commands": crew_tab._commands(crew.server), "home": "", "sep": os.sep},
        "first_flavor": crew_tab.FLAVOR,
        "trees": {},
        "explains": {},
        "runs": [],
        "held": [],
        "steps": steps,
        "crew_server": f"http://127.0.0.1:{crew.server.port}",
        "crew_token": crew.server.token,
        "outcomes": {
            str(code): ui._outcome(ui._Run(code, [], [], False, False), None) for code in range(4)
        },
        "live_report": _report(),
    }
    harness = folder / "m25-10-harness.js"
    harness.write_text(_harness(), encoding="utf-8")
    data = folder / "m25-10-scenario.json"
    data.write_text(json.dumps(scenario), encoding="utf-8")
    done = subprocess.run(
        [_node(), str(harness), str(crew_tab._TEMPLATES / "page.js"), str(data)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=300,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    out: dict[str, Any] = json.loads(done.stdout)
    assert "error" not in out, out["error"]
    assert not out["traps"], out["traps"]
    return out


def test_a_player_opened_from_live_stays_open_under_a_crew_filter_constructed(
    crew_at: Any, tmp_path: Path
) -> None:
    crew = crew_at(crew_tab._three())
    out = _drive(
        crew,
        tmp_path / "node",
        [
            {"crew_tab": True},
            {"crew_set": "crew-rated", "value": "good"},
            {"live_tab": True},
            {"live_open": 0},
        ],
    )
    listed, filtered, live, opened = out["steps"]
    assert len(listed["rows"]) == 3
    assert [r[0] for r in filtered["rows"]] == [KEY_B], filtered["rows"]
    assert live == {"live": [KEY_A]}
    # The Crew tab is shown, its list still filtered, and the player's panel open.
    assert opened["shownViews"] == ["crew-view"]
    assert [r[0] for r in opened["rows"]] == [KEY_B]
    assert opened["player"]["hidden"] is False
    assert opened["player"]["title"] == KEY_A
    assert any(line for line in opened["player"]["lines"])
    shows = [
        b for b in (r["body"] for r in opened["newRequests"]) if b["command"] == ["crew", "show"]
    ]
    assert [b["params"]["name"] for b in shows] == [KEY_A]


def test_a_player_opened_from_the_list_still_closes_when_filtered_out_constructed(
    crew_at: Any, tmp_path: Path
) -> None:
    """The control: the auto-close is unchanged for a player opened from the list."""
    crew = crew_at(crew_tab._three())
    out = _drive(
        crew,
        tmp_path / "node",
        [
            {"crew_tab": True},
            {"crew_open": 0},
            {"crew_set": "crew-rated", "value": "good"},
        ],
    )
    _, opened, filtered = out["steps"]
    assert opened["player"]["hidden"] is False
    assert opened["player"]["title"] not in [r[0] for r in filtered["rows"]]
    assert filtered["player"]["hidden"] is True
