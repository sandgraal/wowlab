"""The Crew tab's Enemies and Friends (M25-08): the landing's two cards,
each with its count, its Nemesis and Rivals and the five most met, and the
list each opens: a row per player with the portrait or the class icon, the
class and race icons from the install's art, name, guild, level, the record
("4 fights, 1-3"), where they were last seen, the badges, and the row's
actions (rate, note, forget through the confirm step; look up).

CONSTRUCTED INPUT. The crew book is built at run time by
`parser/_crew_build.py` inside the captured install of `test_ui_crew.py`,
and every crew command runs through the real server to the real CLI. What a
book cannot give by itself (matches against you, open-world fights, a
record with its two verdicts, what Spy saw, a saved portrait) is laid over
each `crew list --json` report the real CLI printed, field by field, before
the page reads it, so every write still goes to the real CLI and the list
after it is the real one. `art icons` is a constructed report (hashes and
kinds, no image bytes), as `test_ui_art_page.py` builds `art show`'s. Every
key, guild and place is invented; one player's key, guild, race and zone
carry U+202E and U+2028, assembled at run time. Nothing reads or writes a
real install.
"""

# ruff: noqa: F811 - `crew_at` is test_ui_crew's fixture, imported and requested by name

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import test_ui_crew as crew_tab
from test_ui_confirm import _commands
from test_ui_crew import _RAW, LIST, Crew, crew_at  # noqa: F401 - the fixture
from test_ui_explorer import _node, _page_ids

from wowlab_core import pictures, ui

sys.path.insert(0, str(Path(__file__).resolve().parent / "parser"))

from _crew_build import ACCOUNT, FLAVOR, GUILD, KEY_A, KEY_B, KEY_C, KEY_D, book, player

_TEMPLATES = Path(ui.__file__).resolve().parent / "templates"
SHA = {
    name: hashlib.sha256(name.encode()).hexdigest()
    for name in ("mage", "warrior", "human", "human-female", "nightelf-female")
}
PORTRAIT = pictures.ORIGINS["portrait"] + "/invented/portrait-avatar.jpg"
T_SPY = 1_795_700_000

# KEY_A: a friend only (grouped, rated good, a saved portrait). KEY_B: an
# enemy only (two matches against you; your nemesis). KEY_C: both (grouped,
# then an open-world fight; a rival team; on Spy's kill-on-sight list;
# rated bad). KEY_D: an enemy only Spy saw.
_RECORD_B = {
    "fights": 4,
    "first": 1_795_600_000,
    "last": 1_795_650_000,
    "sources": {"match": 4},
    "personal": {"kills": 1, "deaths": 3, "nemesis": True},
    "team": {"wins": 0, "losses": 2, "rival": False},
}
_RECORD_C = {
    "fights": 1,
    "first": 1_795_660_000,
    "last": 1_795_660_000,
    "sources": {"world": 1},
    "personal": {"kills": 1, "deaths": 0, "nemesis": False},
    "team": {"wins": 0, "losses": 3, "rival": True},
}


def _spy(**more: Any) -> dict[str, Any]:
    seen: dict[str, Any] = {
        "source": "spy",
        "last_seen": T_SPY,
        "zone": "Invented Vale",
        "sub_zone": None,
        "is_enemy": True,
        "sightings": 2,
        "kos": False,
    }
    seen.update(more)
    return seen


PATCH: dict[str, dict[str, Any]] = {
    # Spy saw KEY_A long ago and did not say whether as an enemy: unknown,
    # so not an enemy.
    KEY_A: {
        "portrait": PORTRAIT,
        "race": "Human",
        "spy": _spy(is_enemy=None, last_seen=1_700_000_000, sightings=1),
    },
    KEY_B: {
        "met": 0,
        "faced": 2,
        "pvp_side": "against",
        "pvp_last": 1_795_650_000,
        "pvp_map": "Invented Gulch",
        "class_token": "WARRIOR",
        "race": "Human",
        "record": _RECORD_B,
    },
    KEY_C: {
        # One of the two groups was a battleground on your side.
        "allied": 1,
        "world_faced": 1,
        "world_last": 1_795_660_000,
        "world_zone": "Invented Moor",
        "race": "Human",
        "record": _RECORD_C,
        "spy": _spy(kos=True, last_seen=1_795_600_000),
    },
    KEY_D: {
        "met": 0,
        "class_token": None,
        "level": None,
        "guild": None,
        "race": None,
        "spy": _spy(class_token="ROGUE", race="Night Elf", level=29, sightings=1),
    },
}


def _book() -> bytes:
    return book(
        {
            KEY_A: player(rating="good", met=5),
            KEY_B: player(),
            KEY_C: player(rating="bad", met=2),
            KEY_D: player(),
        }
    )


def _image(sha: str) -> dict[str, Any]:
    return {
        "sha256": sha,
        "kind": "png",
        "width": 64,
        "height": 64,
        "bytes": 100,
        "source": "install",
        "added_at": "2026-12-01T00:00:00Z",
        "order": 1,
    }


def _icon(key: str, name: str, sha: str | None, sex: str | None = None) -> dict[str, Any]:
    reason = None if sha else "no install art (constructed)"
    return {
        "id": 1,
        "key": key,
        "name": name,
        "sex": sex,
        "image": _image(SHA[sha]) if sha else None,
        "reason": reason,
    }


def _art_icons() -> str:
    """`art icons --json` (constructed): the Mage's and Warrior's icons, none
    for the Rogue; the Human's two, and only a female one for the Night Elf,
    so the female stands in where the male is missing."""
    report = {
        "level": "install",
        "store": "/invented/art",
        "flavor_folder": FLAVOR,
        "version": "1.60.1.71139",
        "classes": [
            _icon("MAGE", "Mage", "mage"),
            _icon("WARRIOR", "Warrior", "warrior"),
            _icon("ROGUE", "Rogue", None),
        ],
        "races": [
            _icon("Human", "Human", "human", "male"),
            _icon("Human", "Human", "human-female", "female"),
            _icon("NightElf", "Night Elf", None, "male"),
            _icon("NightElf", "Night Elf", "nightelf-female", "female"),
        ],
        "reason": None,
    }
    return json.dumps(report)


_SIDES_VIEW = r"""
// M25-08: each crew list the real CLI printed gets the scenario's fields
// laid over its players before the page reads it.
const crewFetch = ctx.fetch;
ctx.fetch = async (url, opts) => {
  const reply = await crewFetch(url, opts);
  const body = opts && opts.body ? JSON.parse(opts.body) : null;
  if (!(body && Array.isArray(body.command) && body.command.join(" ") === "crew list" && scenario.patch)) return reply;
  const obj = await reply.json();
  const report = JSON.parse(obj.stdout);
  for (const p of report.players || []) Object.assign(p, scenario.patch[p.key] || {});
  obj.stdout = JSON.stringify(report);
  return { ok: reply.ok, status: reply.status, json: async () => obj };
};
function sidesView() {
  const card = (side) => ({
    hidden: ids["crew-home"].hidden,
    count: ids["crew-" + side + "-count"].textContent,
    marks: ids["crew-" + side + "-marks"].textContent,
    top: ids["crew-" + side + "-top"].children.map((li) => li.textContent),
    disabled: ids["crew-" + side + "-open"].disabled,
  });
  const rows = ids["crew-side-rows"].children.map((li) => {
    const all = li.all();
    const name = all.find((e) => e.tagName === "button" && has(e, "hub-open"));
    return {
      cls: li.className,
      key: name ? name.textContent : null,
      badges: all.filter((e) => has(e, "badge")).map((e) => [e.className, e.textContent]),
      facts: all.filter((e) => has(e, "crew-row-facts")).map((e) => e.textContent),
      icons: all.filter((e) => has(e, "crew-icon")).map((e) => ({
        word: e.children.filter((c) => has(c, "unseen")).map((c) => c.textContent).join(""),
        src: e.children.filter((c) => c.tagName === "img").map((c) => String(c.src)) })),
      glyphs: all.filter((e) => has(e, "crew-glyph")).map((e) => e.textContent),
      portraits: all.filter((e) => has(e, "pic-portrait")).map((e) => e.children.filter((c) => c.tagName === "img").map((c) => String(c.src))),
      acts: all.filter((e) => e.tagName === "button" && !has(e, "hub-open")).map((e) => e._text),
      said: all.filter((e) => e.tagName === "button" && !has(e, "hub-open"))
        .map((e) => e.children.filter((c) => has(c, "unseen")).map((c) => c.textContent).join("")),
      text: li.textContent,
    };
  });
  return {
    enemies: card("enemies"), friends: card("friends"),
    side: { hidden: ids["crew-side"].hidden, title: ids["crew-side-title"].textContent, rows: rows },
  };
}
ctx.URL = URL; // as test_ui_pictures.py gives it: a portrait's address is parsed
// Every crew step's view carries the cards and the open list too.
const crewViewBase = crewView;
crewView = () => Object.assign(crewViewBase(), sidesView());
"""

_SIDES_STEPS = r"""
      } else if (step.side_open !== undefined) {
        const before = requests.length;
        ids[step.side_open].fire("click"); await settle();
        out.steps.push(Object.assign(crewView(), { newRequests: requests.slice(before) }));
      } else if (step.side_act !== undefined) {
        const before = requests.length;
        const [key, act] = step.side_act;
        const li = ids["crew-side-rows"].children.find((r) => r.all().some((e) => has(e, "hub-open") && e.textContent === key));
        const button = li ? li.all().find((e) => e.tagName === "button" && e._text === act) : null;
        if (!button) { out.steps.push({ missing: key + " " + act }); continue; }
        button.fire("click"); await settle();
        out.steps.push(Object.assign(crewView(), { newRequests: requests.slice(before) }));
      } else if (step.sides !== undefined) {
        out.steps.push(Object.assign(crewView(), { newRequests: requests.slice() }));
"""


def _harness() -> str:
    text = crew_tab._harness()
    assert text.count(crew_tab._VIEW_ANCHOR) == 1 and text.count(crew_tab._ANCHOR) == 1
    text = text.replace(crew_tab._VIEW_ANCHOR, _SIDES_VIEW + crew_tab._VIEW_ANCHOR, 1)
    return text.replace(crew_tab._ANCHOR, _SIDES_STEPS.lstrip("\n") + crew_tab._ANCHOR, 1)


def _drive(
    crew: Crew,
    folder: Path,
    steps: list[dict[str, Any]],
    *,
    art: bool = True,
    patch: dict[str, dict[str, Any]] | None = None,
) -> Any:
    folder.mkdir(parents=True, exist_ok=True)
    commands = {
        "commands": _commands(crew.server),
        "home": "",
        "sep": os.sep,
        "image_origins": dict(pictures.ORIGINS),
    }
    runs = []
    if art:
        runs.append(
            {"command": ["art", "icons"], "params": {"flavor": FLAVOR}, "stdout": _art_icons()}
        )
    scenario = {
        "ids": _page_ids(),
        "sep": os.sep,
        "commands": commands,
        "first_flavor": FLAVOR,
        "trees": {},
        "explains": {},
        "runs": runs,
        "held": [],
        "steps": [{"crew_tab": True}, {"sides": True}, *steps],
        "crew_server": f"http://127.0.0.1:{crew.server.port}",
        "crew_token": crew.server.token,
        "outcomes": {
            str(code): ui._outcome(ui._Run(code, [], [], False, False), None) for code in range(4)
        },
        "patch": PATCH if patch is None else patch,
        "art": art,
    }
    harness = folder / "m25-08-harness.js"
    harness.write_text(_harness(), encoding="utf-8")
    data = folder / "m25-08-scenario.json"
    data.write_text(json.dumps(scenario), encoding="utf-8")
    done = subprocess.run(
        [_node(), str(harness), str(_TEMPLATES / "page.js"), str(data)],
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
    for step in out["steps"]:
        assert "missing" not in step, step
        assert not _RAW.search(step.get("text", ""))
    return out["steps"][1:]


def _rows(view: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {r["key"]: r for r in view["side"]["rows"]}


def _bodies(step: dict[str, Any]) -> list[dict[str, Any]]:
    return [r["body"] for r in step["newRequests"] if r["body"]]


# ─── the landing ─────────────────────────────────────────────────────────────


def test_the_landing_is_two_cards_with_counts_marks_and_the_most_met_constructed(
    crew_at: Any, tmp_path: Path
) -> None:
    crew = crew_at(_book())
    (landing,) = _drive(crew, tmp_path / "node", [])
    enemies, friends = landing["enemies"], landing["friends"]
    assert enemies["hidden"] is False and landing["side"]["hidden"] is True
    assert enemies["count"] == "3 enemies" and friends["count"] == "2 friends"
    # Python's verdicts, by name, on the card whose side holds them.
    assert enemies["marks"] == f"Nemesis: {KEY_B}. Rivals: {KEY_C}."
    assert friends["marks"] == f"Rivals: {KEY_C}."
    # Most met first: an enemy by fights (the record's), Spy's sightings
    # said apart and only breaking a tie; a friend by groups, a battleground
    # on your side counted once (KEY_C: two groups, one of them a match).
    assert enemies["top"] == [
        f"{KEY_B} fought 4 times",
        f"{KEY_C} fought 1 time, seen 2 times by Spy",
        f"{KEY_D} seen 1 time by Spy",
    ]
    assert friends["top"] == [f"{KEY_A} with you 5 times", f"{KEY_C} with you 2 times"]
    assert enemies["disabled"] is False and friends["disabled"] is False
    # The whole book is still in the table below the cards.
    assert len(landing["rows"]) == 4
    # Every class's and race's icon is read once, with the tab, for the
    # book's flavor; the roster's `art show` is not asked for.
    asked = [b for b in _bodies(landing) if b["command"][0] == "art"]
    assert asked == [{"command": ["art", "icons"], "params": {"flavor": FLAVOR}}]


def test_the_cards_say_when_the_filters_narrow_them_constructed(
    crew_at: Any, tmp_path: Path
) -> None:
    crew = crew_at(_book())
    _, rated, opened = _drive(
        crew,
        tmp_path / "node",
        [{"crew_set": "crew-rated", "value": "good"}, {"side_open": "crew-friends-open"}],
    )
    assert rated["friends"]["count"] == "1 friend, as filtered above"
    assert rated["enemies"]["count"] == "0 enemies, as filtered above"
    assert rated["enemies"]["disabled"] is True
    assert opened["side"]["title"] == "Friends (1, as filtered above)"


def test_a_book_never_turned_on_shows_no_cards_constructed(crew_at: Any, tmp_path: Path) -> None:
    crew = crew_at(None)
    (landing,) = _drive(crew, tmp_path / "node", [], art=False)
    assert landing["enemies"]["hidden"] is True and landing["side"]["hidden"] is True


# ─── the two lists ───────────────────────────────────────────────────────────


def test_the_enemies_list_rows_badges_record_and_icons_constructed(
    crew_at: Any, tmp_path: Path
) -> None:
    crew = crew_at(_book())
    _, opened = _drive(crew, tmp_path / "node", [{"side_open": "crew-enemies-open"}])
    side = opened["side"]
    assert side["hidden"] is False and side["title"] == "Enemies (3)"
    assert opened["enemies"]["hidden"] is True  # the cards make way for the list
    rows = _rows(opened)
    assert set(rows) == {KEY_B, KEY_C, KEY_D}
    b, c, d = rows[KEY_B], rows[KEY_C], rows[KEY_D]
    # Each badge, each its fixed class and words.
    assert b["badges"] == [["badge badge-nemesis", "Nemesis"]]
    assert c["badges"] == [
        ["badge badge-rival", "Rival team"],
        ["badge badge-kos", "Kill on sight"],
        ["badge badge-bad", "Rated bad"],
    ]
    assert d["badges"] == []
    # Level and guild, the record ("fights, your kills-theirs"), and the
    # latest place they were seen.
    (b_facts,) = b["facts"]
    assert b_facts.startswith(f"level 60, {GUILD} · 4 fights, 1-3 · last in a match ")
    assert b_facts.endswith(" in Invented Gulch")
    (c_facts,) = c["facts"]
    assert "· 1 fight, 1-0 · last fought " in c_facts and c_facts.endswith(" in Invented Moor")
    (d_facts,) = d["facts"]
    assert d_facts.startswith("level 29 · no fight kept · last seen by Spy ")
    assert d_facts.endswith(", you were in Invented Vale")
    # Class and race as the install's icons, their names said only to a
    # screen reader (the male race icon, else the female one); a class the
    # install has no icon for, as its name. Never the client's token.
    assert c["icons"] == [
        {"word": "Mage", "src": [f"/api/art/{SHA['mage']}.png"]},
        {"word": "Human", "src": [f"/api/art/{SHA['human']}.png"]},
    ]
    assert c["glyphs"] == [] and b["glyphs"] == []
    assert b["icons"] == [
        {"word": "Warrior", "src": [f"/api/art/{SHA['warrior']}.png"]},
        {"word": "Human", "src": [f"/api/art/{SHA['human']}.png"]},
    ]
    assert d["glyphs"] == ["Rogue"]
    assert d["icons"] == [{"word": "Night Elf", "src": [f"/api/art/{SHA['nightelf-female']}.png"]}]
    for row in rows.values():
        for token in ("MAGE", "WARRIOR", "ROGUE"):
            assert token not in row["text"], row
        assert row["acts"] == ["Rate good", "Rate bad", "Note", "Forget", "Look up"]
    # The icons were read with the tab, not again on opening a list.
    assert [b for b in _bodies(opened) if b["command"][0] == "art"] == []


def test_the_friends_list_opens_from_the_card_itself_constructed(
    crew_at: Any, tmp_path: Path
) -> None:
    crew = crew_at(_book())
    _, opened, back = _drive(
        crew, tmp_path / "node", [{"side_open": "crew-friends"}, {"side_open": "crew-side-back"}]
    )
    assert opened["side"]["title"] == "Friends (2)"
    rows = _rows(opened)
    assert set(rows) == {KEY_A, KEY_C}
    a = rows[KEY_A]
    assert a["badges"] == [["badge badge-good", "Rated good"]]
    (a_facts,) = a["facts"]
    assert a_facts.startswith(f"level 60, {GUILD} · 5 groups · last grouped ")
    # A saved portrait leads; the class and race icons follow it.
    assert a["portraits"] == [[PORTRAIT]]
    assert [i["word"] for i in a["icons"]] == ["Mage", "Human"]
    (c_facts,) = rows[KEY_C]["facts"]
    assert "2 groups (1 a match on your side) · 1 fight, 1-0 against you" in c_facts
    assert back["side"]["hidden"] is True and back["friends"]["hidden"] is False
    assert back["active"] == "crew-enemies-open"


def test_matches_on_your_side_beyond_the_groups_are_said_apart_constructed(
    crew_at: Any, tmp_path: Path
) -> None:
    # KEY_A: no group kept, two matches on your side. KEY_C: two groups and
    # three matches, so the matches cannot all be among the groups.
    patch = {k: dict(v) for k, v in PATCH.items()}
    patch[KEY_A].update(met=0, allied=2, pvp_side="with")
    patch[KEY_C].update(allied=3)
    crew = crew_at(_book())
    landing, opened = _drive(
        crew, tmp_path / "node", [{"side_open": "crew-friends-open"}], patch=patch
    )
    rows = _rows(opened)
    (a_facts,) = rows[KEY_A]["facts"]
    assert " · 2 matches on your side" in a_facts
    assert "0 group" not in a_facts and "(" not in a_facts
    (c_facts,) = rows[KEY_C]["facts"]
    assert "2 groups · 3 matches on your side · 1 fight, 1-0 against you" in c_facts
    assert "of them" not in c_facts and "(" not in c_facts
    # Counted by the larger of groups and matches, never their sum.
    assert landing["friends"]["top"] == [
        f"{KEY_C} with you 3 times",
        f"{KEY_A} with you 2 times",
    ]


def test_a_player_in_both_lists_is_in_both_constructed(crew_at: Any, tmp_path: Path) -> None:
    crew = crew_at(_book())
    _, enemies, _, friends = _drive(
        crew,
        tmp_path / "node",
        [
            {"side_open": "crew-enemies-open"},
            {"side_open": "crew-side-back"},
            {"side_open": "crew-friends-open"},
        ],
    )
    assert KEY_C in _rows(enemies) and KEY_C in _rows(friends)
    assert KEY_A not in _rows(enemies) and KEY_B not in _rows(friends)
    # The same badges either side; the record line says the side's own.
    assert _rows(enemies)[KEY_C]["badges"] == _rows(friends)[KEY_C]["badges"]


def test_without_art_every_class_and_race_is_its_name_constructed(
    crew_at: Any, tmp_path: Path
) -> None:
    crew = crew_at(_book())
    _, opened = _drive(crew, tmp_path / "node", [{"side_open": "crew-enemies-open"}], art=False)
    rows = _rows(opened)
    assert rows[KEY_C]["icons"] == [] and rows[KEY_C]["glyphs"] == ["Mage", "Human"]


# ─── the row actions ─────────────────────────────────────────────────────────


def test_rate_from_a_row_plans_then_confirms_through_the_step_constructed(
    crew_at: Any, tmp_path: Path
) -> None:
    crew = crew_at(_book())
    _, _, planned, confirmed, _, bad = _drive(
        crew,
        tmp_path / "node",
        [
            {"side_open": "crew-enemies-open"},
            {"side_act": [KEY_B, "Rate good"]},
            {"crew_click": "crew-confirm"},
            {"side_open": "crew-enemies-open"},
            {"side_act": [KEY_D, "Rate bad"]},
        ],
    )
    show, plan = _bodies(planned)
    assert show == {
        "command": ["crew", "show"],
        "params": {"account": ACCOUNT, "flavor": FLAVOR, "name": KEY_B},
    }
    assert plan["command"] == ["crew", "rate"]
    assert plan["params"]["name"] == KEY_B and plan["params"]["rating"] == "good"
    assert "confirm" not in plan
    assert planned["player"]["title"] == KEY_B and planned["confirm"]["buttonHidden"] is False
    assert planned["player"]["rate"] == "good"
    assert confirmed["act"]["status"] == "After Confirm: Done (exit code 0)."
    # The list read again shows the new badge.
    assert ["badge badge-good", "Rated good"] in _rows(confirmed)[KEY_B]["badges"]
    rated = next(p for p in crew.report(LIST, {})["players"] if p["key"] == KEY_B)
    assert rated["rating"] == "good"
    plan_bad = _bodies(bad)[-1]
    assert plan_bad["command"] == ["crew", "rate"] and plan_bad["params"]["rating"] == "bad"
    assert plan_bad["params"]["name"] == KEY_D and bad["confirm"]["buttonHidden"] is False


def test_forget_from_a_row_plans_and_confirm_forgets_constructed(
    crew_at: Any, tmp_path: Path
) -> None:
    crew = crew_at(_book())
    _, _, planned, confirmed = _drive(
        crew,
        tmp_path / "node",
        [
            {"side_open": "crew-friends-open"},
            {"side_act": [KEY_A, "Forget"]},
            {"crew_click": "crew-confirm"},
        ],
    )
    plan = _bodies(planned)[-1]
    assert plan["command"] == ["crew", "forget"] and plan["params"]["name"] == KEY_A
    assert planned["confirm"]["buttonHidden"] is False
    assert KEY_A.encode() not in crew.live.read_bytes()
    assert KEY_A not in _rows(confirmed)
    assert confirmed["friends"]["count"] == "1 friend"


def test_note_and_look_up_from_a_row_open_the_player_and_move_the_focus_constructed(
    crew_at: Any, tmp_path: Path
) -> None:
    crew = crew_at(_book())
    before = crew.live.read_bytes()
    _, _, noted, looked = _drive(
        crew,
        tmp_path / "node",
        [
            {"side_open": "crew-enemies-open"},
            {"side_act": [KEY_C, "Note"]},
            {"side_act": [KEY_B, "Look up"]},
        ],
    )
    assert [b["command"] for b in _bodies(noted)] == [["crew", "show"]]
    assert noted["player"]["title"] == KEY_C and noted["active"] == "crew-note-text"
    # Look up: the player's profile links, from the static anchors `crew
    # show` fills; a key whose second part is a realm has no armory link,
    # and the focus lands on the first link there is, else the title.
    assert [b["command"] for b in _bodies(looked)] == [["crew", "show"]]
    assert looked["player"]["title"] == KEY_B
    assert looked["active"] in {
        "crew-profile-armory",
        "crew-profile-raiderio",
        "crew-profile-journey",
        "crew-player-title",
    }
    assert crew.live.read_bytes() == before  # nothing written


# ─── what the rows are made of ───────────────────────────────────────────────


_OPEN_TITLE = "Show everything the crew book keeps about this player"
_ROW_CLASSES = {
    "",
    "crew-row",
    "crew-pics",
    "crew-row-body",
    "crew-row-head",
    "crew-row-facts",
    "crew-row-acts",
    "crew-glyph",
    "art-icon crew-icon",
    "unseen",
    "hub-open",
    "pic pic-portrait",
    "badge badge-nemesis",
    "badge badge-rival",
    "badge badge-kos",
    "badge badge-good",
    "badge badge-bad",
}


def test_rows_carry_crew_data_only_as_text_constructed(crew_at: Any, tmp_path: Path) -> None:
    crew = crew_at(_book())
    _, opened = _drive(crew, tmp_path / "node", [{"side_open": "crew-enemies-open"}])
    rows = [e for e in opened["drawn"] if e["cls"] in _ROW_CLASSES or e["tag"] == "img"]
    assert rows
    for e in opened["drawn"]:
        assert e["id"] == "" and e["href"] is None and e["title"] in ("", _OPEN_TITLE), e
        if e["tag"] == "img":
            assert e["src"] in {
                f"/api/art/{SHA['mage']}.png",
                f"/api/art/{SHA['warrior']}.png",
                f"/api/art/{SHA['nightelf-female']}.png",
                f"/api/art/{SHA['human']}.png",
                PORTRAIT,  # the table's row for KEY_A, as before
            }, e
        else:
            assert e["src"] is None, e
            assert e["cls"] in _ROW_CLASSES | crew_tab._DRAWN_CLASSES, e


# ─── other people's text ─────────────────────────────────────────────────────

_RLO, _LS = chr(0x202E), chr(0x2028)  # right-to-left override, line separator


def _odd(text: str) -> str:
    """`text` with U+202E and U+2028 in it (constructed at run time)."""
    return text[:3] + _RLO + text[3:] + _LS + "end"


def test_a_name_guild_race_and_zone_with_bidi_and_line_controls_show_as_codes_constructed(
    crew_at: Any, tmp_path: Path
) -> None:
    key = "Inven" + _RLO + "tede" + _LS + "x-Fakerealm"
    guild, race, zone = _odd("Invented Guild"), _odd("Invented Race"), _odd("Invented Fen")
    patch = dict(PATCH)
    patch[key] = {
        "met": 0,
        "faced": 9,
        "class_token": "MAGE",
        "guild": guild,
        "race": race,
        "world_faced": 1,
        "world_last": 1_795_900_000,
        "world_zone": zone,
        "record": dict(_RECORD_B, last=1_795_900_000, fights=9),
    }
    crew = crew_at(
        book(
            {
                KEY_A: player(rating="good", met=5),
                KEY_B: player(),
                KEY_C: player(rating="bad", met=2),
                KEY_D: player(),
                key: player(),
            }
        )
    )
    landing, opened = _drive(
        crew, tmp_path / "node", [{"side_open": "crew-enemies-open"}], patch=patch
    )
    shown = crew_tab._visible(key)
    assert "⟨U+202E⟩" in shown and "⟨U+2028⟩" in shown
    # The cards: the Nemesis line and the most met.
    assert f"Nemesis: {shown}, {KEY_B}." in landing["enemies"]["marks"] or (
        f"Nemesis: {KEY_B}, {shown}." in landing["enemies"]["marks"]
    )
    assert landing["enemies"]["top"][0] == f"{shown} fought 9 times"
    # The row: its name button, facts line, race glyph and the screen-reader
    # words of each of its buttons.
    row = _rows(opened)[shown]
    (facts,) = row["facts"]
    assert crew_tab._visible(guild) in facts and crew_tab._visible(zone) in facts
    assert row["glyphs"] == [crew_tab._visible(race)]
    assert row["said"] == [" " + shown] * 5
    for view in (landing, opened):
        assert _LS not in view["text"] and _RLO not in view["text"]
