"""The Live view's match card (M25-10): `live recap --json`'s `match` drawn as
a banner, the place, your line and one row per opponent, and the session
strip above it.

The Live block of `page.js` (sliced by its section comments) is run under
Node with a stand-in DOM, `runJson` answering a CONSTRUCTED
`LiveRecapReport` each time (a won and a lost battleground, an arena, an
opponent in the crew book and one not in it, a session with nothing
compared or no book); the page's art cache holds a CONSTRUCTED character
whose class icon is the install's. Opening a player in Crew from the card
is graded over the real Crew tab in `test_ui_live_crew_open.py`. Skipped
when `node` is not on PATH. Nothing here reads an install or starts a
server.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from wowlab_core import ui

TEMPLATES = Path(ui.__file__).resolve().parent / "templates"
SHA = "a" * 64

_HARNESS = r"""
const fs = require("fs");
const src = fs.readFileSync(process.argv[2], "utf8");
const block = src.slice(src.indexOf("// ─── the Live view"), src.indexOf("// ─── the crew book"));
const replies = JSON.parse(fs.readFileSync(process.argv[3], "utf8"));
class El {
  constructor(tag) { this.tag = tag; this.kids = []; this.text = ""; this.className = ""; this.hidden = false; this.on = {}; this.offsetWidth = 0; }
  set textContent(t) { this.text = String(t); this.kids = []; }
  get textContent() { return this.text + this.kids.map((k) => k.textContent).join(" "); }
  appendChild(k) { this.kids.push(k); return k; }
  replaceChildren(...k) { this.kids = k; this.text = ""; }
  addEventListener(name, fn) { this.on[name] = fn; }
  animate(frames, ms) { this.animated = (this.animated || 0) + 1; }
}
const reduced = process.argv[4] === "reduced";
function matchMedia(q) { return { matches: reduced && q === "(prefers-reduced-motion: reduce)" }; }
const els = {};
function byId(id) { return (els[id] = els[id] || new El("#" + id)); }
const document = { hidden: false, createElement: (t) => new El(t) };
function make(tag, text) { const n = new El(tag); if (text !== undefined) n.textContent = text; return n; }
function announce(el, text) { el.text = text; }
function visible(s) { return typeof s === "string" ? s : ""; }
function api(p) { return p; }
function keyed() { return {}; }
const hubNum = (v) => (typeof v === "number" && Number.isFinite(v) ? v : null);
const hubStr = (v) => (typeof v === "string" && v !== "" ? v : null);
function objects(v) { return (Array.isArray(v) ? v : []).filter((n) => n && typeof n === "object"); }
function plural(n, one, many) { return typeof n === "number" ? n + " " + (n === 1 ? one : many) : "? " + many; }
function crewClass(t) { return t ? t.charAt(0).toUpperCase() + t.slice(1).toLowerCase() : null; }
const art = { chars: [{ classFile: "ROGUE", own: new Map([["class_icon", { source: "install", state: "ready", sha256: "%SHA%", kind: "png" }]]) },
                     { classFile: "MAGE", own: new Map() }] };
function artAddress(c) { return c && c.state === "ready" ? "/api/art/" + c.sha256 + ".png" : null; }
function artInto(box, c) { const img = new El("img"); img.src = artAddress(c); box.kids.unshift(img); }
const opened = [];
const crew = { outside: null };
function showTab(name) { opened.push(["tab", name]); }
function openCrewPlayer(key) { opened.push(["player", key, crew.outside]); }
const runFlavor = { ready: Promise.resolve(), picked: "" };
let n = 0;
async function runJson() { return { data: replies[Math.min(n++, replies.length - 1)] }; }
const timers = [];
function setTimeout(fn) { timers.push(fn); return timers.length; }
function clearTimeout() {}
async function fetch() {
  const body = { found: true, poll_seconds: 3, watch: { flavor_folder: "f", saved: { newest_ns: n }, log: null, cost_us: 10 } };
  return { ok: true, json: async () => body };
}
const tick = () => new Promise((r) => global.setImmediate(r));
eval(block + "\nglobalThis.L = { startLive, liveState };");
function dump(el) {
  return { tag: el.tag, text: el.text, cls: el.className, hidden: el.hidden, src: el.src, title: el.title, animated: el.animated || 0, kids: el.kids.map(dump) };
}
(async () => {
  const out = [];
  globalThis.L.startLive();
  for (let r = 0; r < replies.length; r++) {
    for (let i = 0; i < 8; i++) await tick();
    const t2 = (id) => byId(id).text;
    out.push({ card: dump(byId("live-card")), banner: t2("live-banner"), result: dump(byId("live-result")),
      where: t2("live-where"), you: t2("live-you"), crewWords: dump(byId("live-crew-words")), foes: dump(byId("live-foes")),
      strip: dump(byId("live-strip")), items: byId("live-strip-items").kids.map((k) => k.text),
      lines: byId("live-match-lines").kids.map((k) => k.text) });
    const t = timers.pop(); if (t) t();
  }
  const foes = byId("live-foes").kids;
  for (const li of foes) for (const k of li.kids) if (k.on.click) k.on.click();
  console.log(JSON.stringify({ out, opened }));
})();
"""


def _match(**more: Any) -> dict[str, Any]:
    m: dict[str, Any] = {
        "log": "WoWCombatLog-040126_021630.txt",
        "zone": "Invented Test Valley",
        "instance_id": 489,
        "start": 100,
        "over": True,
        "arena": False,
        "killing_blows": 2,
        "deaths": 1,
        "result": "won",
        "result_from": "crew_book",
        "opponents": [],
    }
    m.update(more)
    return m


def _foe(key: str, crew: dict[str, Any] | None, **more: Any) -> dict[str, Any]:
    foe = {"key": key, "hits": 3, "killed_by_you": True, "killed_you": False, "crew": crew}
    foe.update(more)
    return foe


ROGUE = {
    "class_token": "ROGUE",
    "race": "Orc",
    "faced": 3,
    "faced_won": 1,
    "nemesis": True,
    "rival": False,
}
MAGE = {**ROGUE, "class_token": "MAGE", "race": None, "faced": 0, "nemesis": False}
SESSION: dict[str, Any] = {"since_ns": 1, "not_compared": None, "matches": [], "opponents": []}
BOOK_OFF = "the crew book is turned off (turn it on in game with /wowlab crew on)"


def _report(
    match: dict[str, Any] | None, session: dict[str, Any] | None = None, **more: Any
) -> dict[str, Any]:
    report: dict[str, Any] = {
        "lines": ["Match line.", "", "Session line."],
        "match": match,
        "session": session,
        "crew_book": "on",
        "crew_words": None,
        "result_words": "Result: won (from the crew book).",
    }
    report.update(more)
    return report


def _run(tmp_path: Path, replies: list[dict[str, Any]], motion: str = "full") -> dict[str, Any]:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not on PATH: the page's Live block is run under Node")
    script = tmp_path / "m25-10-live-card.js"
    script.write_text(_HARNESS.replace("%SHA%", SHA), encoding="utf-8")
    data = tmp_path / "m25-10-replies.json"
    data.write_text(json.dumps(replies), encoding="utf-8")
    done = subprocess.run(
        [node, str(script), str(TEMPLATES / "page.js"), str(data), motion],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    got: dict[str, Any] = json.loads(done.stdout)
    return got


def _parts(
    tmp_path: Path, replies: list[dict[str, Any]], motion: str = "full"
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = _run(tmp_path, replies, motion)["out"]
    return out


def test_a_won_battleground_draws_a_won_banner_and_opens_crew_constructed(
    tmp_path: Path,
) -> None:
    got = _run(tmp_path, [_report(_match(opponents=[_foe("Inventedd-Otherfakerealm", ROGUE)]))])
    card = got["out"][0]["card"]
    assert card["tag"] == "#live-card" and card["hidden"] is False
    assert "live-won" in card["cls"].split() and card["animated"] == 1
    # A row of a player in the book opens their Crew entry, marked as opened
    # from outside the list (so a Crew filter does not close it).
    assert got["opened"] == [
        ["tab", "crew"],
        ["player", "Inventedd-Otherfakerealm", "Inventedd-Otherfakerealm"],
    ]


def test_the_strip_counts_the_books_matches_and_nemeses_met_constructed(
    tmp_path: Path,
) -> None:
    session = {
        **SESSION,
        "matches": [{"won": True}, {"won": False}, {"won": True}],
        "opponents": [
            {"key": "Inventedd-Otherfakerealm", "crew": ROGUE},
            {"key": "Inventedm-Fakerealm", "crew": MAGE},
        ],
    }
    match = _match(opponents=[_foe("Inventedz-Fakerealm", ROGUE)])
    (drawn,) = _parts(tmp_path, [_report(match, session)])
    assert drawn["strip"]["hidden"] is False
    # Only the session's opponents: the match's nemesis is on its own row.
    assert drawn["items"] == [
        "3 matches",
        "2 won",
        "1 lost",
        "Nemesis met: Inventedd-Otherfakerealm",
    ]
    # The text lines stay, behind "As text".
    assert drawn["lines"] == ["Match line."]


def test_the_strip_says_why_when_nothing_was_compared_constructed(tmp_path: Path) -> None:
    none = {**SESSION, "since_ns": None, "not_compared": "wowlab has no earlier save"}
    nothing, missing, unreadable, off, never = _parts(
        tmp_path,
        [
            _report(None, none),
            _report(None, SESSION, crew_book="missing"),
            _report(None, SESSION, crew_book="unreadable"),
            _report(None, SESSION, crew_book="off"),
            _report(None, SESSION, crew_book="not_turned_on"),
        ],
    )
    assert nothing["items"] == ["Matches not counted: wowlab has no earlier save"]
    assert missing["items"] == ["Matches not counted: no crew book was found"]
    assert unreadable["items"] == ["Matches not counted: the crew book could not be read"]
    assert off["items"] == ["Matches not counted: " + BOOK_OFF]
    assert never["items"][0].startswith("Matches not counted: the crew book is not turned on")
    for drawn in (nothing, missing, unreadable, off, never):
        assert drawn["strip"]["hidden"] is False
        assert not any(i.endswith(" won") or i.endswith(" lost") for i in drawn["items"])


def test_won_lost_and_arena_banners_constructed(tmp_path: Path) -> None:
    why = "Result: not in the combat log; the crew book saves it at your next /reload or logout."
    arena = _match(start=900, arena=True, zone="Invented Arena", result=None, result_from=None)
    won, lost, open_arena, same, going = _parts(
        tmp_path,
        [
            _report(_match()),
            _report(_match(start=500, result="lost", result_from="log", killing_blows=0, deaths=4)),
            _report(arena, result_words=why),
            _report(arena, result_words=why),
            _report(
                _match(start=1300, over=False, result=None, result_from=None, killing_blows=None),
                result_words="Result: not in the combat log yet.",
            ),
        ],
    )
    assert won["banner"] == "Match: won (from the crew book)" and "live-won" in won["card"]["cls"]
    assert won["result"]["hidden"] is True
    assert won["where"] == "Invented Test Valley"
    assert won["you"] == "You: 2 killing blows, 1 deaths"
    assert lost["banner"] == "Match: lost (from the combat log)"
    assert "live-lost" in lost["card"]["cls"]
    assert lost["you"] == "You: 0 killing blows, 4 deaths"
    assert open_arena["banner"] == "Arena: result not known"
    assert (open_arena["result"]["hidden"], open_arena["result"]["text"]) == (False, why)
    assert "live-open" in open_arena["card"]["cls"]
    assert going["banner"] == "Match: no end in the log yet"
    assert going["you"] == "You: not known, the combat log was off"
    # A new match slides in; the same match read again does not.
    assert [r["card"]["animated"] for r in (won, lost, open_arena, same, going)] == [1, 2, 3, 3, 4]


def test_reduced_motion_draws_the_card_without_sliding_constructed(tmp_path: Path) -> None:
    won, lost = _parts(
        tmp_path,
        [_report(_match()), _report(_match(start=500, result="lost"))],
        "reduced",
    )
    assert lost["banner"] == "Match: lost (from the crew book)" and lost["card"]["hidden"] is False
    assert [won["card"]["animated"], lost["card"]["animated"]] == [0, 0]


def test_an_opponent_in_the_book_and_one_not_constructed(tmp_path: Path) -> None:
    warlock = {**MAGE, "class_token": "warlock", "faced": 2, "faced_won": None}
    (drawn,) = _parts(
        tmp_path,
        [
            _report(
                _match(
                    opponents=[
                        _foe("Inventedd-Otherfakerealm", ROGUE),
                        _foe("Inventedm-Fakerealm", MAGE, hits=1),
                        _foe("Inventedw-Fakerealm", warlock),
                        _foe("Inventedb-Fakerealm", None, killed_by_you=False, killed_you=True),
                    ]
                )
            )
        ],
    )
    rogue, mage, lock, stranger = drawn["foes"]["kids"]
    # In the book: the install's class icon, a button to Crew, the record, Nemesis.
    icon, name, how, badge = rogue["kids"]
    assert (icon["tag"], icon["text"], icon["cls"]) == ("span", "", "live-icon live-pic")
    assert [(k["tag"], k["src"]) for k in icon["kids"]] == [("img", f"/api/art/{SHA}.png")]
    assert (name["tag"], name["text"]) == ("button", "Inventedd-Otherfakerealm")
    assert name["title"] == "Open this player in Crew"
    assert how["text"] == (
        "Rogue Orc · 3 hits · you killed them · 3 matches against you in your crew book "
        "(as of your last save), your side won 1"
    )
    assert (badge["text"], badge["cls"]) == ("Nemesis", "badge badge-nemesis")
    # A class with no icon from the game folder: its name in the tile, once.
    icon, name, how = mage["kids"]
    assert (icon["tag"], icon["text"], icon["kids"]) == ("span", "Mage", [])
    assert how["text"] == "1 hit · you killed them · no match against you in your crew book"
    # A count with no number of wins leaves that clause out.
    icon, name, how = lock["kids"]
    assert icon["text"] == "Warlock"
    assert how["text"].endswith("2 matches against you in your crew book (as of your last save)")
    # Not in the book: no link, no class, said so.
    icon, name, how, badge = stranger["kids"]
    assert (icon["tag"], icon["text"]) == ("span", "?")
    assert (name["tag"], name["text"]) == ("span", "Inventedb-Fakerealm")
    assert how["text"] == "3 hits · they killed you"
    assert (badge["text"], badge["cls"]) == ("Not in your crew book", "badge")


def test_the_class_icon_is_found_whatever_the_case_constructed(tmp_path: Path) -> None:
    foe = _foe("Inventedd-Otherfakerealm", {**ROGUE, "class_token": "Rogue"})
    (drawn,) = _parts(tmp_path, [_report(_match(opponents=[foe]))])
    (row,) = drawn["foes"]["kids"]
    assert row["kids"][0]["cls"] == "live-icon live-pic"


def test_the_crew_words_show_on_the_card_constructed(tmp_path: Path) -> None:
    said = "The crew database cannot be read now (locked)."
    plain, locked = _parts(
        tmp_path,
        [_report(_match()), _report(_match(start=500), crew_words=said)],
    )
    assert plain["crewWords"]["hidden"] is True
    assert (locked["crewWords"]["hidden"], locked["crewWords"]["text"]) == (False, said)


def test_no_match_hides_the_card_and_no_session_the_strip_constructed(tmp_path: Path) -> None:
    (drawn,) = _parts(tmp_path, [_report(None)])
    assert drawn["card"]["hidden"] is True and drawn["strip"]["hidden"] is True


def test_the_card_is_in_the_page_and_draws_text_only() -> None:
    html = (TEMPLATES / "page.html").read_text(encoding="utf-8")
    for needed in (
        "live-strip",
        "live-strip-items",
        "live-card",
        "live-banner",
        "live-result",
        "live-where",
        "live-you",
        "live-crew-words",
        "live-foes",
    ):
        assert f'id="{needed}"' in html, needed
    assert "Since your earlier save, as the crew book saved them:" in html
    script = (TEMPLATES / "page.js").read_text(encoding="utf-8")
    block = script[script.index("// ─── the Live view") : script.index("// ─── the crew book")]
    assert "innerHTML" not in block and "insertAdjacentHTML" not in block
