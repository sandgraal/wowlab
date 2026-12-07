"""The Practice tab's timeline, comparison and match from Live (M25-14),
under Node.

Driven with the stand-in DOM and the flavor picker's install of
`test_ui_flavor_picker.py`, as `test_ui_practice_driven.py` drives the tab.
The `log practice` replies are what the real CLI printed (`--json`) on a
tree copied into `tmp_path` holding two real logs: the owner's beta fight
and the owner's open-world fight (`fixtures/macos/` and
`fixtures/macos-71139/`). The Live view's two requests are answered here,
as `test_ui_live_crew_open.py` answers them: `/api/live` with a watch and
`live recap` with a CONSTRUCTED report whose match is the open-world
fight's log and times. Nothing reads or writes a real install.
"""

from __future__ import annotations

import json
import math
import os
import shutil
from pathlib import Path
from typing import Any

import platformdirs
import pytest
import test_ui_flavor_picker as picker
from test_practice import BETA, FIXTURES
from test_practice import FLAVOR as LOG_FLAVOR
from test_ui_flavor_picker import EMPTY, FLAVOR
from typer.testing import CliRunner

from wowlab_core import cli, combatlog, practice, worldpvp
from wowlab_core import install as discovery

home = picker.home
install = picker.install
server = picker.server
timed = picker.timed
two = picker.two
no_env_flavor = picker.no_env_flavor

PVP = FIXTURES / "macos-71139" / "forever" / "Logs" / "WoWCombatLog-080227_122158.txt"
ZONE = "Invented Test Valley"

_VIEW = r"""
function practiceCompareView() {
  // Each body row, with its table's caption.
  const rowsOf = (box) => box.all().filter((e) => e.tagName === "tr" && e.parentElement && e.parentElement.tagName === "tbody")
    .map((tr) => ({ cells: tr.children.map((td) => td.textContent), marked: has(tr, "practice-marked"),
      table: (tr.parentElement.parentElement.children.find((c) => c.tagName === "caption") || { textContent: "" }).textContent }));
  const svgOf = (box) => ({
    busy: box.all().filter((e) => e.tagName === "polyline" && has(e, "practice-busy")).length,
    idle: box.all().filter((e) => e.tagName === "polyline" && has(e, "practice-idle")).map((e) => e.getAttribute("points")),
    casts: box.all().filter((e) => e.tagName === "circle" && has(e, "practice-cast")).length,
    svgs: box.all().filter((e) => e.tagName === "svg").map((e) => e.getAttribute("aria-hidden")),
  });
  const summary = ids["practice-summary-body"];
  const compare = ids["practice-compare-body"];
  return {
    shownViews: Object.keys(ids).filter((id) => id.endsWith("-view") && !ids[id].hidden),
    status: ids["practice-status"].textContent,
    picked: ids["practice-log"].value,
    segmentButtons: ids["practice-segments"].all().filter((e) => e.tagName === "button").map((e) => e.textContent),
    segmentWords: ids["practice-segments"].all().filter((e) => e.tagName === "p").map((e) => e.textContent),
    summaryHidden: ids["practice-summary"].hidden,
    summaryTitle: ids["practice-summary-title"].textContent,
    summaryText: summary.all().filter((e) => e.tagName === "p").map((e) => e.textContent),
    summaryRows: rowsOf(summary),
    summarySvg: svgOf(summary),
    pinHidden: ids["practice-pin"].hidden,
    baseHidden: ids["practice-base"].hidden,
    baseSaid: ids["practice-base-said"].textContent,
    windowHidden: ids["practice-window"].hidden,
    windowSaid: ids["practice-window-said"].textContent,
    compareHidden: ids["practice-compare"].hidden,
    compareTitle: ids["practice-compare-title"].textContent,
    compareText: compare.all().filter((e) => e.tagName === "p").map((e) => e.textContent),
    compareCaptions: compare.all().filter((e) => e.tagName === "caption").map((e) => e.textContent),
    compareHeads: compare.all().filter((e) => e.tagName === "th").map((e) => e.textContent).slice(0, 5),
    compareRows: rowsOf(compare),
    compareSvg: svgOf(compare),
    livePracticeHidden: ids["live-practice"].hidden,
  };
}
const practiceFetch = ctx.fetch;
ctx.fetch = async (url, opts) => {
  const body = opts && opts.body ? JSON.parse(opts.body) : null;
  if (String(url).includes("/api/live")) {
    const watch = { flavor_folder: "f", saved: { newest_ns: 1 }, log: null, cost_us: 1 };
    return { ok: true, status: 200, json: async () => ({ found: true, poll_seconds: 3600, watch: watch }) };
  }
  if (body && Array.isArray(body.command) && body.command[0] === "live") {
    requests.push({ url: String(url), body: body });
    const run = { exit_code: 0, stdout: JSON.stringify(scenario.live_report), stderr: "", timed_out: false, truncated: false };
    return { ok: true, status: 200, json: async () => run };
  }
  return practiceFetch(url, opts);
};
"""

_STEPS = r"""
      } else if (step.practice_tab !== undefined) {
        const before = requests.length;
        ids["tab-practice"].fire("click"); for (let i = 0; i < 6; i++) await tick();
        out.steps.push(Object.assign(practiceCompareView(), { newRequests: requests.slice(before) }));
      } else if (step.practice_button !== undefined) {
        // A segment row's button, by its words and its row (from 0).
        const before = requests.length;
        const rows = ids["practice-segments"].all().filter((e) => e.tagName === "tr" && e.parentElement && e.parentElement.tagName === "tbody");
        const row = rows[step.row || 0];
        const button = row ? row.all().find((e) => e.tagName === "button" && e.textContent === step.practice_button) : null;
        if (!button) { out.steps.push({ missing: "button " + step.practice_button }); continue; }
        button.fire("click"); for (let i = 0; i < 6; i++) await tick();
        out.steps.push(Object.assign(practiceCompareView(), { newRequests: requests.slice(before) }));
      } else if (step.practice_click !== undefined) {
        const before = requests.length;
        if (step.log !== undefined) ids["practice-log"].value = step.log;
        ids[step.practice_click].fire("click"); for (let i = 0; i < 6; i++) await tick();
        out.steps.push(Object.assign(practiceCompareView(), { newRequests: requests.slice(before) }));
      } else if (step.live_tab !== undefined) {
        ids["sec-live"].fire("click");
        for (let i = 0; i < 50; i++) await tick();
        out.steps.push(practiceCompareView());
      } else if (step.live_practice !== undefined) {
        const before = requests.length;
        ids["live-practice"].fire("click");
        for (let i = 0; i < 12; i++) await tick();
        out.steps.push(Object.assign(practiceCompareView(), { newRequests: requests.slice(before) }));
"""

_ANCHOR = "      } else if (step.preview !== undefined) {\n"
_VIEW_ANCHOR = "vm.createContext(ctx);\n"


def _harness() -> str:
    text = picker._CHAR_HARNESS()
    assert text.count(_ANCHOR) == 1 and text.count(_VIEW_ANCHOR) == 1
    # After the context is made, so `ctx.fetch` is the harness's own stub.
    text = text.replace(_VIEW_ANCHOR, _VIEW_ANCHOR + _VIEW, 1)
    return text.replace(_ANCHOR, _STEPS.lstrip("\n") + _ANCHOR, 1)


# ─── what the real CLI printed ───────────────────────────────────────────────


def _cli_reports(tmp_path: Path, asks: list[dict[str, Any]]) -> list[str]:
    """`wowlab log practice --json` with each of `asks`' parameters, on a
    tree in `tmp_path` holding the two real logs."""
    root = tmp_path / "practice-tree" / "World of Warcraft"
    logs = root / LOG_FLAVOR / "Logs"
    logs.mkdir(parents=True)
    shutil.copy2(FIXTURES / "macos-71037" / ".build.info", root / ".build.info")
    shutil.copy2(
        FIXTURES / "macos-71037" / "forever" / ".flavor.info", root / LOG_FLAVOR / ".flavor.info"
    )
    # The open-world fight is the newer log, so it is the one read first.
    for when, log in enumerate((BETA, PVP), 1):
        shutil.copy2(log, logs / log.name)
        os.utime(logs / log.name, ns=(when * 10**18, when * 10**18))
    out: list[str] = []
    with pytest.MonkeyPatch.context() as mp:
        data = tmp_path / "practice-tree" / "userdata"
        mp.setattr(platformdirs, "user_data_path", lambda *a, **k: data / "wowlab")
        mp.setenv(discovery.ENV_ROOT, str(root))
        mp.delenv(discovery.ENV_FLAVOR, raising=False)
        for ask in asks:
            argv = ["log", "practice", "--json"]
            for name, value in ask.items():
                option = {"with_segment": "--with", "with_file": "--with-file"}.get(
                    name, "--" + name
                )
                argv += [option, str(value)]
            result = CliRunner().invoke(cli.app, argv)
            assert result.exit_code == 0, (argv, result.stdout, result.stderr)
            out.append(result.stdout)
    return out


def _match_times() -> tuple[int, int]:
    (segment,) = practice.find_segments(combatlog.read_log(PVP)).segments
    since, until = worldpvp.seconds_of(segment.start), worldpvp.seconds_of(segment.end)
    assert since is not None and until is not None
    return since, until


def _live_report(**more: Any) -> dict[str, Any]:
    since, until = _match_times()
    match = {
        "log": PVP.name,
        "zone": ZONE,
        "instance_id": 1,
        "start": since,
        "end": until,
        "over": True,
        "arena": False,
        "killing_blows": 1,
        "deaths": 0,
        "logged": 198,
        "result": "won",
        "result_from": "log",
        "opponents": [],
    }
    match.update(more)
    return {
        "lines": ["Match line."],
        "match": match,
        "session": None,
        "crew_book": "on",
        "crew_words": None,
        "result_words": None,
    }


def _drive(
    folder: Path, steps: list[dict[str, Any]], runs: list[dict[str, Any]], live: dict[str, Any]
) -> dict[str, Any]:
    scenario = picker._scenario(picker_server[0], steps, [FLAVOR, EMPTY])
    scenario["runs"] += runs
    scenario["live_report"] = live
    original = picker.char_tab._harness
    picker.char_tab._harness = _harness
    try:
        return picker.char_tab._drive(folder, scenario)
    finally:
        picker.char_tab._harness = original


picker_server: list[Any] = []


@pytest.fixture
def page(server: Any, two: Path) -> Any:
    picker_server[:] = [server]
    yield
    picker_server.clear()


def _run(params: dict[str, Any], stdout: str) -> dict[str, Any]:
    return {
        "command": ["log", "practice"],
        "params": {"flavor": FLAVOR, **params},
        "stdout": stdout,
        "exit_code": 0,
    }


def _js_round(x: float) -> int:
    """`Math.round`: halves go up."""
    return math.floor(x + 0.5)


def _bodies(step: dict[str, Any]) -> list[dict[str, Any]]:
    return [r["body"] for r in step["newRequests"] if r["body"]["command"] == ["log", "practice"]]


# ─── the timeline and the comparison ─────────────────────────────────────────


def test_a_summary_draws_its_timeline(page: Any, tmp_path: Path) -> None:
    listing, summary = _cli_reports(tmp_path, [{}, {"file": PVP.name, "segment": 1}])
    out = _drive(
        tmp_path / "node",
        [{"practice_tab": True}, {"practice_button": "Show"}],
        [_run({}, listing), _run({"file": PVP.name, "segment": 1}, summary)],
        _live_report(),
    )
    opened, shown = out["steps"]
    # Nothing compared yet: each row has Show only, and no pin is kept.
    assert opened["segmentButtons"] == ["Show"]
    assert opened["baseHidden"] is True and opened["compareHidden"] is True
    assert shown["summaryHidden"] is False and shown["pinHidden"] is False
    report = json.loads(summary)["summary"]
    timeline = report["timeline"]
    svg = shown["summarySvg"]
    # One dot per cast, one bar per cast that kept you busy, one per idle stretch.
    assert svg["casts"] == len(timeline["casts"]) == report["casts"]
    assert svg["busy"] == sum(1 for c in timeline["casts"] if c["end"] > c["start"])
    assert len(svg["idle"]) == len(timeline["idle"]) >= 1
    assert svg["svgs"] == ["true"]  # hidden from screen readers; the table is read
    idle_rows = [r["cells"] for r in shown["summaryRows"] if r["table"] == "Idle stretches"]
    assert len(idle_rows) == len(timeline["idle"])
    first = timeline["idle"][0]
    assert [first["after"], first["before"] or ""] == idle_rows[0][3:5]
    assert idle_rows[0][1] == f"{first['seconds']:.1f} s"
    # What the log shows inside each stretch (D1): the open-world fight's
    # stun, blind and death are named where they fell, nowhere else.
    for row, stretch in zip(idle_rows, timeline["idle"], strict=True):
        assert ("you died" in row[5]) is stretch["died"]
        for name in stretch["debuffs"]:
            assert name in row[5]
    dying = next(r for r, i in zip(idle_rows, timeline["idle"], strict=True) if i["died"])
    assert "you died" in dying[5] and "failed: " in dying[5]
    assert any("Cheap Shot" in r[5] for r in idle_rows)
    assert any(t.startswith("Timeline: ") and "idle for a global cooldown or more" in t
               for t in shown["summaryText"])  # fmt: skip


def test_two_segments_of_two_logs_compare_side_by_side(page: Any, tmp_path: Path) -> None:
    compare_params = {"file": BETA.name, "segment": 1, "with_segment": 1, "with_file": PVP.name}
    listing, summary, beta, compared = _cli_reports(
        tmp_path,
        [{}, {"file": PVP.name, "segment": 1}, {"file": BETA.name}, compare_params],
    )
    out = _drive(
        tmp_path / "node",
        [
            {"practice_tab": True},
            {"practice_button": "Show"},
            {"practice_click": "practice-pin"},
            {"practice_click": "practice-read", "log": BETA.name},
            {"practice_button": "Compare"},
            {"practice_click": "practice-unpin"},
        ],
        [
            _run({}, listing),
            _run({"file": PVP.name, "segment": 1}, summary),
            _run({"file": BETA.name}, beta),
            _run(compare_params, compared),
        ],
        _live_report(),
    )
    _, _, pinned, other_log, comparing, unpinned = out["steps"]
    # Pinned: said, the pin is gone, and the pinned row offers no Compare with itself.
    assert pinned["baseHidden"] is False
    assert (
        pinned["baseSaid"]
        == f"Comparing with segment 1 of {PVP.name}: choose Compare on another segment."
    )
    assert pinned["pinHidden"] is True
    assert pinned["segmentButtons"] == ["Show"]
    # Another log: its rows offer Compare.
    assert other_log["segmentButtons"] == ["Show", "Compare"]
    assert _bodies(comparing) == [
        {"command": ["log", "practice"], "params": {"flavor": FLAVOR, **compare_params}}
    ]
    assert comparing["compareHidden"] is False and comparing["summaryHidden"] is True
    assert comparing["compareTitle"] == (
        f"Segment 1 of {PVP.name} (base) → segment 1 of {BETA.name}"
    )
    assert comparing["compareHeads"] == [
        "",
        f"Segment 1 (base, {PVP.name})",
        "Segment 1",
        "Change",
        "",
    ]
    assert comparing["compareCaptions"][:3] == ["Overall", "Casts a minute", "Buffs on you"]
    data = json.loads(compared)["comparison"]
    compared_rows = [r for r in comparing["compareRows"] if r["table"] != "Idle stretches"]
    marked = [r for r in compared_rows if r["marked"]]
    # Every marked number is drawn marked and says so; nothing else does.
    assert len(marked) == data["marked"] > 0
    assert {r["cells"][4] for r in marked} == {"Worth a look"}
    assert {r["cells"][4] for r in compared_rows if not r["marked"]} <= {""}
    rows = {r["cells"][0]: r for r in compared_rows}
    corruption = next(c for c in data["spells"] if c["spell_name"] == "Corruption")
    assert rows["Corruption (2 and 2 casts)"]["cells"][1:3] == [
        str(round(corruption["per_minute"]["base"] * 10) / 10).removesuffix(".0"),
        str(round(corruption["per_minute"]["attempt"] * 10) / 10).removesuffix(".0"),
    ]
    busy = rows["Busy casting or on the global cooldown"]
    change = data["gcd_busy"]["change"]
    assert busy["cells"][1:4] == [
        f"{_js_round(data['gcd_busy']['base'] * 100)}%",
        f"{_js_round(data['gcd_busy']['attempt'] * 100)}%",
        ("+" if change > 0 else "\N{MINUS SIGN}") + f"{_js_round(abs(change) * 100)} points",
    ]
    assert busy["marked"] is data["gcd_busy"]["marked"]
    assert rows["Length"]["marked"] is False
    # Counts as rates and shares (D5), and each side's casts with no row (D2).
    assert "Pauses over 3 s a minute" in rows
    assert "Share idle for a global cooldown or more" in rows
    no_row = rows["Casts of spells with no row in the spell table (counted as taking no time)"]
    assert no_row["marked"] is False
    assert no_row["cells"][1:3] == [
        str(int(data["no_gcd_data"]["base"])),
        str(int(data["no_gcd_data"]["attempt"])),
    ]
    # Both timelines, the base's first.
    assert len(comparing["compareSvg"]["svgs"]) == 2
    assert comparing["compareText"][0].endswith(
        "differences marked worth a look: a share that moved 5 points or more, a rate a tenth "
        "of the base or more and at least 0.5, a time a second or more. Counts are compared a minute or as a "
        "share, so segments of different lengths compare."
    )
    # The two logs' versions (D6), in the command's own words.
    assert comparing["compareText"][1] == json.loads(compared)["builds_words"]
    # Stop comparing: no base, no Compare.
    assert unpinned["baseHidden"] is True
    assert unpinned["segmentButtons"] == ["Show"]


def test_a_comparison_with_a_log_now_gone_drops_the_base(page: Any, tmp_path: Path) -> None:
    compare_params = {"file": PVP.name, "segment": 1, "with_segment": 1, "with_file": BETA.name}
    listing, beta, summary_beta = _cli_reports(
        tmp_path, [{}, {"file": BETA.name}, {"file": BETA.name, "segment": 1}]
    )
    gone = {
        "command": ["log", "practice"],
        "params": {"flavor": FLAVOR, **compare_params},
        "stdout": "",
        "stderr": f"wowlab: no combat log '{BETA.name}' under Logs/ (logs: {PVP.name})",
        "exit_code": 2,
    }
    out = _drive(
        tmp_path / "node",
        [
            {"practice_tab": True},
            {"practice_click": "practice-read", "log": BETA.name},
            {"practice_button": "Show"},
            {"practice_click": "practice-pin"},
            {"practice_click": "practice-read", "log": PVP.name},
            {"practice_button": "Compare"},
        ],
        [
            _run({}, listing),
            _run({"file": PVP.name}, listing),
            _run({"file": BETA.name}, beta),
            _run({"file": BETA.name, "segment": 1}, summary_beta),
            gone,
        ],
        _live_report(),
    )
    failed = out["steps"][-1]
    assert failed["baseHidden"] is True
    assert failed["status"].startswith("wowlab: no combat log")
    # The log read stays: only the base is dropped.
    assert failed["picked"] == PVP.name and failed["segmentButtons"] == ["Show"]


# ─── from the Live card ──────────────────────────────────────────────────────


def test_a_match_opens_from_the_live_card(page: Any, tmp_path: Path) -> None:
    since, until = _match_times()
    window = {"file": PVP.name, "since": since, "until": until}
    listing, summary = _cli_reports(tmp_path, [window, {**window, "segment": 1}])
    assert len(json.loads(listing)["segments"]) == 1
    out = _drive(
        tmp_path / "node",
        [{"live_tab": True}, {"live_practice": True}, {"practice_click": "practice-window-clear"}],
        [
            _run(window, listing),
            _run({**window, "segment": 1}, summary),
            _run({"file": PVP.name}, listing),
        ],
        _live_report(),
    )
    live, opened, whole = out["steps"]
    assert live["livePracticeHidden"] is False
    # The match's log and times, then its one segment, at once.
    assert _bodies(opened) == [
        {"command": ["log", "practice"], "params": {"flavor": FLAVOR, **window}},
        {"command": ["log", "practice"], "params": {"flavor": FLAVOR, **window, "segment": 1}},
    ]
    assert opened["shownViews"] == ["practice-view"]
    assert opened["windowHidden"] is False
    assert opened["windowSaid"].startswith(f"Showing only the match in {ZONE} from the Live card, ")
    assert opened["windowSaid"].endswith(f", in {PVP.name}.")
    assert opened["summaryHidden"] is False
    assert opened["summaryTitle"].startswith("Segment 1: ")
    # A window's segment is not numbered as the log lists it: no pin.
    assert opened["pinHidden"] is True
    assert opened["segmentWords"][0].startswith("Between the match's start and end")
    assert opened["summarySvg"]["casts"] == json.loads(summary)["summary"]["casts"]
    # The whole log again: the window is dropped.
    assert _bodies(whole) == [
        {"command": ["log", "practice"], "params": {"flavor": FLAVOR, "file": PVP.name}}
    ]
    assert whole["windowHidden"] is True


@pytest.mark.parametrize(
    "match",
    [{"end": None}, {"logged": 0}, {"log": None}],
    ids=["no-end", "log-off", "no-log"],
)
def test_a_match_with_nothing_to_read_offers_no_practice_constructed(
    page: Any, tmp_path: Path, match: dict[str, Any]
) -> None:
    out = _drive(tmp_path / "node", [{"live_tab": True}], [], _live_report(**match))
    (live,) = out["steps"]
    assert live["livePracticeHidden"] is True


# ─── the page's own rules ────────────────────────────────────────────────────

_TEMPLATES = Path(cli.__file__).resolve().parents[1] / "ui" / "templates"
_JS = (_TEMPLATES / "page.js").read_text(encoding="utf-8")
_HTML = (_TEMPLATES / "page.html").read_text(encoding="utf-8")


def test_the_new_controls_are_in_the_page() -> None:
    for needed in (
        "practice-window",
        "practice-window-said",
        "practice-window-clear",
        "practice-base",
        "practice-base-said",
        "practice-unpin",
        "practice-pin",
        "practice-compare",
        "practice-compare-title",
        "practice-compare-body",
        "live-practice",
    ):
        assert f'id="{needed}"' in _HTML, needed
    live = _HTML[_HTML.index('<div id="live-card"') :]
    assert live.index('id="live-practice"') < live.index("</div>")


def test_the_strip_helpers_write_numbers_only() -> None:
    """The timeline's shapes go through `svgNum`: what reaches an attribute
    is a number's text, whatever it is given."""
    start = _JS.index("  function svgNum(n) {")
    helpers = _JS[start : _JS.index("  const HISTORY_FEW", start)]
    for name in ("svgChart", "svgLine", "svgDot", "svgLabel"):
        body = helpers[helpers.index(f"function {name}(") :]
        body = body[: body.index("\n  }\n")]
        for call in body.split("setAttribute(")[1:]:
            value = call.split(",", 1)[1]
            assert "svgNum(" in value or value.strip().startswith('"true"'), (name, call)
    # Spell names reach the strip nowhere: only numbers and literal classes.
    section = _JS[_JS.index("// ─── practice (M22-20) ───") :]
    for call in ("svgLine(", "svgDot(", "svgLabel("):
        for args in section.split(call)[1:]:
            line = args.split("\n", 1)[0]
            assert "spell_name" not in line and ".after" not in line and ".before" not in line
