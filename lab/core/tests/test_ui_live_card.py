"""The Live view's match card (M25-10): `live recap --json`'s `match` drawn as
a banner, the place, your line and one row per opponent, and the session
strip above it.

The Live block of `page.js` (sliced by its section comments) is run under
Node with a stand-in DOM, `runJson` answering a CONSTRUCTED
`LiveRecapReport` each time (a won and a lost battleground, an arena, an
opponent in the crew book and one not in it); the page's art cache holds a
CONSTRUCTED character whose class icon is the install's. Skipped when `node`
is not on PATH. Nothing here reads an install or starts a server.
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
function crewClass(t) { return t ? t.charAt(0) + t.slice(1).toLowerCase() : null; }
const art = { chars: [{ classFile: "ROGUE", slots: new Map([["class_icon", { source: "install", state: "ready", sha256: "%SHA%", kind: "png" }]]) },
                     { classFile: "MAGE", slots: new Map([["class_icon", { source: "pin", state: "ready", sha256: "%SHA%", kind: "png" }]]) }] };
function artAddress(c) { return c && c.state === "ready" ? "/api/art/" + c.sha256 + ".png" : null; }
function artInto(box, c) { const img = new El("img"); img.src = artAddress(c); box.kids.unshift(img); }
const opened = [];
function showTab(name) { opened.push(["tab", name]); }
function openCrewPlayer(key) { opened.push(["player", key]); }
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
    out.push({ card: dump(byId("live-card")), strip: dump(byId("live-strip")), lines: dump(byId("live-match-lines")) });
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


def _report(match: dict[str, Any] | None, session: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"lines": ["Match line.", "", "Session line."], "match": match, "session": session}


def _run(tmp_path: Path, replies: list[dict[str, Any]]) -> dict[str, Any]:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not on PATH: the page's Live block is run under Node")
    script = tmp_path / "m25-10-live-card.js"
    script.write_text(_HARNESS.replace("%SHA%", SHA), encoding="utf-8")
    data = tmp_path / "m25-10-replies.json"
    data.write_text(json.dumps(replies), encoding="utf-8")
    done = subprocess.run(
        [node, str(script), str(TEMPLATES / "page.js"), str(data)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    got: dict[str, Any] = json.loads(done.stdout)
    return got


def _kid(card: dict[str, Any], tag: str) -> dict[str, Any]:
    (found,) = [k for k in card["kids"] if k["tag"] == tag]
    return found


def _texts(node: dict[str, Any]) -> str:
    return " ".join([node["text"], *(_texts(k) for k in node["kids"])]).strip()


def test_a_won_battleground_draws_a_won_banner_and_rows_constructed(tmp_path: Path) -> None:
    got = _run(
        tmp_path,
        [_report(_match(opponents=[_foe("Inventedd-Otherfakerealm", ROGUE)]))],
    )
    card = got["out"][0]["card"]
    assert card["tag"] == "#live-card" and card["hidden"] is False
    assert "live-won" in card["cls"].split() and card["animated"] == 1
    # A row of a player in the book opens their Crew entry.
    assert got["opened"] == [["tab", "crew"], ["player", "Inventedd-Otherfakerealm"]]


def test_the_card_parts_say_the_match_constructed(tmp_path: Path) -> None:
    replies = [
        _report(
            _match(
                opponents=[
                    _foe("Inventedd-Otherfakerealm", ROGUE),
                    _foe("Inventedb-Fakerealm", None, hits=1, killed_by_you=False, killed_you=True),
                ]
            ),
            {"matches": [{"won": True}, {"won": False}, {"won": True}], "opponents": []},
        )
    ]
    got = _run(tmp_path, replies)
    strip = got["out"][0]["strip"]
    assert strip["hidden"] is False
    assert [k["text"] for k in strip["kids"]] == [
        "3 matches",
        "2 won",
        "1 lost",
        "Nemesis met: Inventedd-Otherfakerealm",
    ]
    # The text lines stay, behind "As text".
    assert [k["text"] for k in got["out"][0]["lines"]["kids"]] == ["Match line."]


def _parts(
    tmp_path: Path, replies: list[dict[str, Any]], motion: str = "full"
) -> list[dict[str, Any]]:
    """Each reply's banner, place, your line and rows, read from a harness
    that dumps them by id."""
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not on PATH: the page's Live block is run under Node")
    script = _HARNESS.replace(
        'out.push({ card: dump(byId("live-card")), strip: dump(byId("live-strip")), lines: dump(byId("live-match-lines")) });',
        'out.push({ card: dump(byId("live-card")), banner: byId("live-banner").text, where: byId("live-where").text, you: byId("live-you").text, foes: dump(byId("live-foes")) });',
    )
    assert script != _HARNESS
    path = tmp_path / "m25-10-live-parts.js"
    path.write_text(script.replace("%SHA%", SHA), encoding="utf-8")
    data = tmp_path / "m25-10-parts.json"
    data.write_text(json.dumps(replies), encoding="utf-8")
    done = subprocess.run(
        [node, str(path), str(TEMPLATES / "page.js"), str(data), motion],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    out: list[dict[str, Any]] = json.loads(done.stdout)["out"]
    return out


def test_won_lost_and_arena_banners_constructed(tmp_path: Path) -> None:
    won, lost, arena, same = _parts(
        tmp_path,
        [
            _report(_match()),
            _report(_match(start=500, result="lost", killing_blows=0, deaths=4)),
            _report(_match(start=900, arena=True, zone="Invented Arena", result=None)),
            _report(_match(start=900, arena=True, zone="Invented Arena", result=None)),
        ],
    )
    assert won["banner"] == "Match: won" and "live-won" in won["card"]["cls"]
    assert won["where"] == "Invented Test Valley"
    assert won["you"] == "You: 2 killing blows, 1 deaths"
    assert lost["banner"] == "Match: lost" and "live-lost" in lost["card"]["cls"]
    assert lost["you"] == "You: 0 killing blows, 4 deaths"
    assert arena["banner"] == "Arena: result not known yet"
    assert "live-open" in arena["card"]["cls"]
    # A new match slides in; the same match read again does not.
    assert [r["card"]["animated"] for r in (won, lost, arena, same)] == [1, 2, 3, 3]


def test_reduced_motion_draws_the_card_without_sliding_constructed(tmp_path: Path) -> None:
    won, lost = _parts(
        tmp_path, [_report(_match()), _report(_match(start=500, result="lost"))], "reduced"
    )
    assert lost["banner"] == "Match: lost" and lost["card"]["hidden"] is False
    assert [won["card"]["animated"], lost["card"]["animated"]] == [0, 0]


def test_an_opponent_in_the_book_and_one_not_constructed(tmp_path: Path) -> None:
    (drawn,) = _parts(
        tmp_path,
        [
            _report(
                _match(
                    opponents=[
                        _foe("Inventedd-Otherfakerealm", ROGUE),
                        _foe("Inventedm-Fakerealm", MAGE, hits=1),
                        _foe("Inventedb-Fakerealm", None, killed_by_you=False, killed_you=True),
                    ]
                )
            )
        ],
    )
    rogue, mage, stranger = drawn["foes"]["kids"]
    # In the book: the install's class icon, a button to Crew, the record, Nemesis.
    icon, name, how, badge = rogue["kids"]
    assert (icon["tag"], icon["text"]) == ("span", "")
    assert [(k["tag"], k["src"]) for k in icon["kids"]] == [("img", f"/api/art/{SHA}.png")]
    assert (name["tag"], name["text"]) == ("button", "Inventedd-Otherfakerealm")
    assert name["title"] == "Open this player in Crew"
    assert how["text"] == (
        "Rogue Orc · 3 hits · you killed them · 3 matches against you, you won 1"
    )
    assert (badge["text"], badge["cls"]) == ("Nemesis", "badge badge-nemesis")
    # A class whose only icon is a pin of yours: no icon, its letter.
    icon, name, how = mage["kids"]
    assert (icon["tag"], icon["text"], icon["kids"]) == ("span", "M", [])
    assert how["text"] == "Mage · 1 hit · you killed them · no match against you kept"
    # Not in the book: no link, no class, said so.
    icon, name, how, badge = stranger["kids"]
    assert (icon["tag"], icon["text"]) == ("span", "?")
    assert (name["tag"], name["text"]) == ("span", "Inventedb-Fakerealm")
    assert how["text"] == "3 hits · they killed you"
    assert (badge["text"], badge["cls"]) == ("Not in your crew book", "badge")


def test_no_match_hides_the_card_and_no_session_the_strip_constructed(tmp_path: Path) -> None:
    (drawn,) = _parts(tmp_path, [_report(None)])
    assert drawn["card"]["hidden"] is True


def test_the_card_is_in_the_page_and_draws_text_only() -> None:
    html = (TEMPLATES / "page.html").read_text(encoding="utf-8")
    for needed in ("live-strip", "live-card", "live-banner", "live-where", "live-you", "live-foes"):
        assert f'id="{needed}"' in html, needed
    script = (TEMPLATES / "page.js").read_text(encoding="utf-8")
    block = script[script.index("// ─── the Live view") : script.index("// ─── the crew book")]
    assert "innerHTML" not in block and "insertAdjacentHTML" not in block
