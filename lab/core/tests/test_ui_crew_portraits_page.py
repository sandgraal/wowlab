"""The Crew tab's "Fetch portraits for this page" (M25-09, owner decision
of 2026-12-06; ADR-0040 (2)): nothing is asked of Blizzard before the
click; on the click, `blizzard status` (which asks Blizzard nothing) and
then one `blizzard fetch` for each player the page lists, and none for a
player on another page; then the list is read again, so a portrait a fetch
saved shows on its row, and a row whose fetch was refused or found no
profile stays as it was. Without an API client, nothing is fetched.

CONSTRUCTED INPUT. The crew book is built at run time by
`parser/_crew_build.py` inside a copy of the captured install
`fixtures/macos-70888/`, and every crew run goes through the real server to
the real CLI (`test_ui_crew_sides.py`'s harness, with no field laid over
the lists). The two `blizzard` commands are answered by a stand-in: no
request reaches Blizzard. When a fetch it answers "found", the stand-in
writes the saved profile that `bnet.save_profile` made, in a staging
folder, from an invented profile (its portrait address invented in the
shape of Blizzard's), into the server's user data directory, as the real
command would. Nothing reads or writes a real install.
"""

# ruff: noqa: F811 - `crew_at` is test_ui_crew's fixture, imported and requested by name

from __future__ import annotations

import base64
import json
import sys
from pathlib import Path
from typing import Any

import platformdirs
import pytest
import test_ui_crew_sides as sides
from test_crew_portraits import AVATAR, _save
from test_ui_crew import crew_at  # noqa: F401 - the fixture

from wowlab_core import pictures

sys.path.insert(0, str(Path(__file__).resolve().parent / "parser"))

from _crew_build import FLAVOR, KEY_A, KEY_B, KEY_C, T0, T1, book, many_keys, player

FILLER = many_keys(122)[:120]  # 97 of them on the first page, 23 on the second
ONCE = many_keys(122)[120:]  # two met once
# What `blizzard fetch` prints and exits with for a character Blizzard has no
# profile of: a report, exit 1 (as the real command does).
NOT_FOUND = {
    "code": 1,
    "stdout": json.dumps({"configured": True, "fetched": True, "profile": None}),
    "stderr": "",
}


def _error(kind: str, message: str) -> dict[str, Any]:
    """What the real `blizzard fetch --json` prints when it ends in an error:
    the CLI's error object on stdout (`ErrorReport`: the error's class, the
    line, the exit code), the same line on stderr, exit 1."""
    report = {"kind": kind, "message": message, "exit_code": 1, "notes": []}
    return {"code": 1, "stdout": json.dumps(report, indent=2), "stderr": f"wowlab: {message}\n"}


# The client refused (invented words, in the real shape).
REFUSED = _error("BnetRefusedError", "invented: Blizzard refused the client")
# Blizzard asked to slow down (invented words, in the real shape).
SLOW_DOWN = _error("BnetRefusedError", "invented: Blizzard asked wowlab to slow down")
# A name Blizzard's addresses cannot take (invented words, in the real shape).
BAD_NAME = _error("BnetNameError", "invented: a name Blizzard's addresses cannot take")
SETUP = "No Blizzard API client is kept: invented setup words."

_JS = r"""
const m2509View = crewView;
crewView = () => Object.assign(m2509View(), { onceNote: ids["crew-once-note"].hidden ? null : ids["crew-once-note"].textContent });
const m2509 = JSON.parse(fs.readFileSync(scenario.m2509, "utf-8"));
const m2509Fetch = ctx.fetch;
ctx.fetch = async (url, opts) => {
  const body = opts && opts.body ? JSON.parse(opts.body) : null;
  const key = body && Array.isArray(body.command) ? body.command.join(" ") : "";
  if (key !== "blizzard status" && key !== "blizzard fetch") return m2509Fetch(url, opts);
  requests.push({ url: String(url), body: body });
  inflight += 1;
  try {
    let r = { code: 0, stdout: m2509.status, stderr: "" };
    if (key === "blizzard fetch") {
      r = m2509.fetch[body.params.name] || m2509.missing;
      for (const f of r.files || []) {
        fs.mkdirSync(f.dir, { recursive: true });
        fs.writeFileSync(f.path, Buffer.from(f.b64, "base64"));
      }
    }
    const outcome = (scenario.outcomes || {})[String(r.code)];
    return { ok: true, status: 200, json: async () => ({ exit_code: r.code, timed_out: false, truncated: false,
      outcome: outcome, stdout: r.stdout, stderr: r.stderr || "" }) };
  } finally {
    inflight -= 1;
  }
};
"""


# Two clicks with no wait between them, as a quick double-click.
_TWICE = r"""
      } else if (step.click_twice !== undefined) {
        const before = requests.length;
        ids[step.click_twice].fire("click"); ids[step.click_twice].fire("click"); await settle();
        out.steps.push(Object.assign(crewView(), { newRequests: requests.slice(before) }));
"""


def _book() -> bytes:
    players = {
        KEY_A: player(met=5, last=T1 + 30),
        KEY_B: player(met=5, last=T1 + 20),
        KEY_C: player(met=5, last=T1 + 10),
    }
    players.update({k: player(met=2, last=T0) for k in FILLER})
    # Two met once: left out of the list, said once under the cards.
    players.update({k: player(met=1, last=T0) for k in ONCE})
    return book(players)


def _profile_files(
    staging: Path, data: Path, monkeypatch: pytest.MonkeyPatch
) -> list[dict[str, str]]:
    """What `blizzard fetch` would save for KEY_A, made by `bnet.save_profile`
    in `staging` and placed, by the same relative path, under `data`."""
    with monkeypatch.context() as mp:
        mp.setattr(platformdirs, "user_data_path", lambda *a, **k: staging)
        _save(KEY_A, [("avatar", AVATAR)])
    files = []
    for f in sorted(p for p in staging.rglob("*") if p.is_file()):
        target = data / f.relative_to(staging)
        files.append(
            {
                "dir": str(target.parent),
                "path": str(target),
                "b64": base64.b64encode(f.read_bytes()).decode("ascii"),
            }
        )
    assert files
    return files


def _drive(
    crew: Any,
    folder: Path,
    steps: list[dict[str, Any]],
    answers: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> Any:
    folder.mkdir(parents=True, exist_ok=True)
    data = folder / "m25-09-blizzard.json"
    data.write_text(json.dumps(answers), encoding="utf-8")
    original = sides._harness

    def harness() -> str:
        text = original()
        anchor = sides.crew_tab._VIEW_ANCHOR
        steps = sides.crew_tab._ANCHOR
        assert text.count(anchor) == 1 and text.count(steps) == 1
        text = text.replace(steps, _TWICE + steps, 1)
        return text.replace(anchor, _JS + anchor, 1)

    monkeypatch.setattr(sides, "_harness", harness)
    # The scenario names the answers' file; `sides._drive` builds the rest.
    real_dumps = json.dumps

    def dumps(value: Any, *a: Any, **k: Any) -> str:
        if isinstance(value, dict) and "crew_server" in value:
            value = {**value, "m2509": str(data)}
        return real_dumps(value, *a, **k)

    monkeypatch.setattr(sides.json, "dumps", dumps)
    return sides._drive(crew, folder / "node", steps, art=False, patch={})


def _blizzard(view: dict[str, Any]) -> list[dict[str, Any]]:
    return [b for b in sides._bodies(view) if b["command"][0] == "blizzard"]


def _side(view: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {r["key"]: r for r in view["side"]["rows"]}


def test_one_fetch_per_player_on_the_page_and_only_on_the_click_constructed(
    crew_at: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    crew = crew_at(_book())
    found = {
        "code": 0,
        "stdout": json.dumps({"configured": True, "fetched": True}),
        "files": _profile_files(tmp_path / "staging", crew.data, monkeypatch),
    }
    answers = {
        "status": json.dumps({"configured": True, "credentials_path": "<HOME>/x", "setup": None}),
        # KEY_A: found; everyone else: no profile (a report, so the run goes on).
        "fetch": {KEY_A: found},
        "missing": NOT_FOUND,
    }
    steps: list[dict[str, Any]] = [
        {"side_open": "crew-friends-open"},
        {"crew_click": "crew-next"},
        {"crew_click": "crew-prev"},
        {"crew_click": "crew-portraits"},
    ]
    landing, opened, nxt, back, fetched = _drive(crew, tmp_path, steps, answers, monkeypatch)
    # The cards count one page; those seen once are said once, for the book.
    assert landing["friends"]["count"] == "100 friends, on this page"
    assert "seen once" not in landing["enemies"]["count"]
    assert landing["onceNote"] == "2 people seen once are not counted."
    assert opened["onceNote"] == landing["onceNote"]
    # Nothing is asked of Blizzard before the click.
    for view in (landing, opened, nxt, back):
        assert _blizzard(view) == []
    page = [r["key"] for r in back["side"]["rows"]]
    assert len(page) == 100 and page[:3] == [KEY_A, KEY_B, KEY_C]
    # The click: the client's state, then one fetch per player on the page,
    # in the page's order, for the book's flavor; none for the next page.
    asked = _blizzard(fetched)
    assert asked[0] == {"command": ["blizzard", "status"], "params": {}}
    names = [b["params"]["name"] for b in asked[1:]]
    assert names == page
    assert all(
        b
        == {
            "command": ["blizzard", "fetch"],
            "params": {"name": b["params"]["name"], "flavor": FLAVOR},
        }
        for b in asked[1:]
    )
    assert not set(names) & {r["key"] for r in nxt["side"]["rows"]}
    # Then the list is read again: KEY_A's saved portrait shows; the rows
    # with no profile are as they were.
    lists = [b for b in sides._bodies(fetched) if b["command"] == ["crew", "list"]]
    assert len(lists) == 1
    before, after = _side(back), _side(fetched)
    assert before[KEY_A]["portraits"] == [] and after[KEY_A]["portraits"] == [[AVATAR]]
    assert pictures.portrait_url(AVATAR) == AVATAR
    for key in (KEY_B, KEY_C, FILLER[0]):
        assert after[key] == before[key]
    assert fetched["status"] == "Asked the armory for 100 players on this page; 1 answered."


def test_without_an_api_client_nothing_is_fetched_constructed(
    crew_at: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    crew = crew_at(_book())
    answers = {
        "status": json.dumps({"configured": False, "credentials_path": "<HOME>/x", "setup": SETUP}),
        "fetch": {},
        "missing": NOT_FOUND,
    }
    _landing, opened, clicked, again = _drive(
        crew,
        tmp_path,
        [
            {"side_open": "crew-friends-open"},
            {"crew_click": "crew-portraits"},
            {"crew_click": "crew-portraits"},
        ],
        answers,
        monkeypatch,
    )
    assert _blizzard(clicked) == [{"command": ["blizzard", "status"], "params": {}}]
    assert clicked["status"] == SETUP
    assert _side(clicked) == _side(opened)
    # The button is on again after that answer: a second click asks again.
    assert _blizzard(again) == [{"command": ["blizzard", "status"], "params": {}}]


def test_a_double_click_starts_one_run_constructed(
    crew_at: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    crew = crew_at(_book())
    answers = {
        "status": json.dumps({"configured": True, "credentials_path": "<HOME>/x", "setup": None}),
        "fetch": {},
        "missing": NOT_FOUND,
    }
    _landing, opened, clicked = _drive(
        crew,
        tmp_path,
        [{"side_open": "crew-friends-open"}, {"click_twice": "crew-portraits"}],
        answers,
        monkeypatch,
    )
    page = [r["key"] for r in opened["side"]["rows"]]
    asked = _blizzard(clicked)
    assert [b["command"] for b in asked].count(["blizzard", "status"]) == 1
    names = [b["params"]["name"] for b in asked if b["command"] == ["blizzard", "fetch"]]
    assert sorted(names) == sorted(page) and len(names) == len(set(names)) == 100


def test_a_refusal_stops_the_run_and_a_missing_profile_does_not_constructed(
    crew_at: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    crew = crew_at(_book())
    answers = {
        "status": json.dumps({"configured": True, "credentials_path": "<HOME>/x", "setup": None}),
        # KEY_A and KEY_B: no profile, and the run goes on; KEY_C: the client
        # is refused, and nothing more is asked.
        "fetch": {KEY_C: REFUSED},
        "missing": NOT_FOUND,
    }
    _landing, opened, fetched = _drive(
        crew,
        tmp_path,
        [{"side_open": "crew-friends-open"}, {"crew_click": "crew-portraits"}],
        answers,
        monkeypatch,
    )
    names = [
        b["params"]["name"] for b in _blizzard(fetched) if b["command"] == ["blizzard", "fetch"]
    ]
    assert names == [KEY_A, KEY_B, KEY_C]
    assert fetched["status"] == (
        "Asked the armory for 3 players on this page; 0 answered. "
        "Stopped there: wowlab: invented: Blizzard refused the client"
    )
    assert _side(fetched) == _side(opened)


@pytest.mark.parametrize(
    "stop",
    [
        pytest.param(SLOW_DOWN, id="slow_down"),
        pytest.param({"code": 1, "stdout": "", "stderr": "wowlab: invented\n"}, id="no_report"),
    ],
)
def test_a_slow_down_or_no_report_stops_and_a_bad_name_is_skipped_constructed(
    crew_at: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, stop: dict[str, Any]
) -> None:
    crew = crew_at(_book())
    answers = {
        "status": json.dumps({"configured": True, "credentials_path": "<HOME>/x", "setup": None}),
        # KEY_A: a name the addresses cannot take, skipped; KEY_B: no
        # profile; KEY_C: the run stops there.
        "fetch": {KEY_A: BAD_NAME, KEY_C: stop},
        "missing": NOT_FOUND,
    }
    _landing, opened, fetched = _drive(
        crew,
        tmp_path,
        [{"side_open": "crew-friends-open"}, {"crew_click": "crew-portraits"}],
        answers,
        monkeypatch,
    )
    names = [
        b["params"]["name"] for b in _blizzard(fetched) if b["command"] == ["blizzard", "fetch"]
    ]
    assert names == [KEY_A, KEY_B, KEY_C]
    assert fetched["status"] == (
        "Asked the armory for 2 players on this page; 0 answered. "
        "Not asked, as the armory's addresses cannot take the name: 1. "
        "Stopped there: " + stop["stderr"].strip()
    )
    assert _side(fetched) == _side(opened)


def test_bad_names_are_skipped_and_the_run_goes_on_constructed(
    crew_at: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    crew = crew_at(_book())
    answers = {
        "status": json.dumps({"configured": True, "credentials_path": "<HOME>/x", "setup": None}),
        "fetch": {KEY_A: BAD_NAME, KEY_B: BAD_NAME},
        "missing": NOT_FOUND,
    }
    _landing, opened, fetched = _drive(
        crew,
        tmp_path,
        [{"side_open": "crew-friends-open"}, {"crew_click": "crew-portraits"}],
        answers,
        monkeypatch,
    )
    fetches = [b for b in _blizzard(fetched) if b["command"] == ["blizzard", "fetch"]]
    assert len(fetches) == 100
    assert fetched["status"] == (
        "Asked the armory for 98 players on this page; 0 answered. "
        "Not asked, as the armory's addresses cannot take the name: 2."
    )
    assert _side(fetched) == _side(opened)
