"""The Character tab's history panel (M17-03, docs/LAB_PLAN.md §19 CW-2).

Driven under Node on the harness of `test_ui_character.py` (the stand-in DOM
of `test_ui_explorer.py`: HTML sinks throw; navigation, attributes outside
the closed set, SVG outside its closed set of elements and attributes, and
forbidden elements are trapped), fed what the real CLI printed. The install
is the captured tree (`fixtures/macos/`) copied into `tmp_path` with its
flavor folder named as its provenance row says.

The history with several saves is `wowlab char history --json` run here,
over a snapshot store in `tmp_path` (the user data directory redirected, as
`test_cli_char_history.py` does): the picked character's WowLab.lua is given
three real lab-addon records, one per snapshot, each with its own save time,
then the first record again as the file in the install (a restore):

1. `macos/`'s record of this character (schema 1, client 70009);
2. `macos-70058/`'s record of this character (schema 1, client 70058);
3. `macos-70425/`'s record of `Labchard-Labrealme` (schema 3);
4. live: the bytes of 1 again, at a later time.

Putting another character folder's record in this one is the constructed
part of the sequence (`cross-capture` in the test ids). Cases labelled
`constructed` are boundary or hostile inputs (L8): a file that cannot be
read, a refused or failed run, and report text replaced with markup and
control characters. Nothing reads or writes a real install.
"""

from __future__ import annotations

import json
import os
import re
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import platformdirs
import pytest
import test_ui_character as gear_tab
import test_ui_explorer as first_stage
from test_ui_character import ACCOUNT, NEWER, NEWER_NS, _gear_params, _lab_file, _local
from test_ui_explorer import FLAVOR, IMG, RLO, _node
from typer.testing import CliRunner

from wowlab_core import cli, gear, snapshot

home = first_stage.home
install = first_stage.install
server = first_stage.server
timed = gear_tab.timed

_TEMPLATES = gear_tab._TEMPLATES
FIXTURES = Path(__file__).resolve().parent / "fixtures"
SV = "SavedVariables/WowLab.lua"
HISTORY = ["char", "history"]

DAY = 86_400 * 10**9
T1 = NEWER_NS
T2 = T1 + DAY
T3 = T2 + DAY
T_LIVE = T3 + DAY


def _record(tree: str, character: str) -> bytes:
    return (FIXTURES / tree / "forever" / "WTF" / "Account" / ACCOUNT / character / SV).read_bytes()


R1 = _record("macos", NEWER)
R2 = _record("macos-70058", NEWER)
R3 = _record("macos-70425", "1/Labchard-Labrealme")


# ─── the harness: the gear tab's, with a step that reads this panel ──────────

_VIEW = r"""
ctx.URL = URL;  // as test_ui_pictures.py gives it: a picture's address is parsed (M25-13)
function historyView() {
  const box = ids["char-history"];
  const all = box.all();
  const cls = (c) => all.filter((e) => has(e, c));
  const table = cls("history-table")[0] || null;
  const list = cls("history-list")[0] || null;
  const tl = ids["char-timeline"].all();
  return {
    text: box.textContent,
    lines: all.filter((e) => e.tagName === "p").map((e) => ({ cls: e.className, text: e.textContent })),
    errors: cls("char-error").map((e) => e.textContent),
    // The Timeline (M25-13): its figures, its chart, its captions, its
    // range buttons, its markers, the hover line and a save opened.
    figures: tl.filter((e) => has(e, "progress-figure")).map((f) => f.children.map((c) => c.textContent)),
    progress: tl.filter((e) => e.tagName === "p" && !has(e, "timeline-hover") && !has(e, "timeline-legend")).map((e) => e.textContent),
    legend: tl.filter((e) => has(e, "timeline-key")).map((e) => e.textContent),
    ranges: tl.filter((e) => has(e, "timeline-range")).map((b) => [b.textContent, b.getAttribute("aria-pressed")]),
    slots: tl.filter((e) => has(e, "timeline-slot")).map((li) => {
      const b = li.children.find((e) => has(e, "timeline-mark"));
      if (!b) return null;
      const img = b.all().find((e) => e.tagName === "img");
      return { cls: b.className, title: b.title, label: b.getAttribute("aria-label"),
        expanded: b.getAttribute("aria-expanded"), text: b.textContent, img: img ? img.src : null,
        pic: b.all().some((e) => has(e, "pic")) };
    }),
    hover: tl.filter((e) => has(e, "timeline-hover")).map((e) => ({ role: e.getAttribute("role"), text: e.textContent,
      items: e.all().filter((x) => has(x, "item-name")).map((x) => [x.textContent, x.className]) })),
    diff: tl.filter((e) => has(e, "timeline-diff")).map((d) => ({
      head: d.all().filter((e) => e.tagName === "h4").map((e) => e.textContent)[0],
      lines: d.all().filter((e) => e.tagName === "li").map((e) => e.textContent) })),
    timelineText: ids["char-timeline"].textContent,
    charts: tl.filter((e) => e.tagName === "svg").map((s) => ({
      ns: s.ns, viewBox: s.getAttribute("viewBox"), hidden: s.getAttribute("aria-hidden"),
      lines: s.all().filter((e) => e.tagName === "polyline" && has(e, "history-line")).map((e) => e.getAttribute("points")),
      ilvlLines: s.all().filter((e) => e.tagName === "polyline" && has(e, "timeline-ilvl")).map((e) => e.getAttribute("points")),
      dots: s.all().filter((e) => e.tagName === "circle" && has(e, "history-dot")).map((e) => [Number(e.getAttribute("cx")), Number(e.getAttribute("cy"))]),
      ilvlDots: s.all().filter((e) => e.tagName === "circle" && has(e, "timeline-ilvl-dot")).map((e) => [Number(e.getAttribute("cx")), Number(e.getAttribute("cy"))]),
      labels: s.all().filter((e) => e.tagName === "text").map((e) => e.textContent),
      tags: s.all().map((e) => e.tagName) })),
    table: table && {
      role: table.getAttribute("role"), label: table.getAttribute("aria-label"), tabIndex: table.tabIndex,
      caption: (table.all().find((e) => e.tagName === "caption") || { textContent: null }).textContent,
      head: table.all().filter((e) => e.tagName === "th" && e.scope === "col").map((e) => e.textContent),
      rows: table.all().filter((e) => e.tagName === "tr").slice(1).map((tr) => ({
        cells: tr.children.map((c) => c._text), restored: tr.children[0].textContent, title: tr.children[0].title,
        ilvlTitle: tr.children[2].title,
        scope: tr.children[0].scope })) },
    changes: list ? list.children.map((li) => ({ when: li.children[0].textContent,
      items: li.children[1].children.map((c) => c.textContent) })) : [],
    headings: all.filter((e) => e.tagName === "h4").map((e) => e.textContent),
    missing: cls("char-slots").map((ul) => ul.children.map((li) => li.textContent)),
    notes: cls("char-notes").flatMap((ul) => ul.children.map((li) => li.textContent)),
    summary: all.filter((e) => e.tagName === "summary").map((e) => e.textContent),
    status: ids["char-status"].textContent,
    gearRows: ids["char-gear"].all().filter((e) => has(e, "gear-row")).length,
    history: all.filter((e) => e.tagName === "svg").length,
  };
}
"""

_STEPS = r"""
      } else if (step.history !== undefined) {
        out.steps.push(historyView());
      } else if (step.mark !== undefined) {
        // A Timeline marker (M25-13), by its place among the markers drawn:
        // hovered (`mouseenter`), focused, or clicked.
        const marks = ids["char-timeline"].all().filter((e) => has(e, "timeline-mark"));
        if (!marks[step.mark]) { out.steps.push({ missing: "mark " + step.mark }); continue; }
        marks[step.mark].fire(step.event || "click"); await tick();
        out.steps.push(historyView());
      } else if (step.range !== undefined) {
        const button = ids["char-timeline"].all().find((e) => has(e, "timeline-range") && e.textContent === step.range);
        if (!button) { out.steps.push({ missing: "range " + step.range }); continue; }
        button.fire("click"); await tick();
        out.steps.push(historyView());
      } else if (step.close !== undefined) {
        const button = ids["char-timeline"].all().find((e) => has(e, "timeline-close"));
        if (!button) { out.steps.push({ missing: "close" }); continue; }
        button.fire("click"); await tick();
        out.steps.push(historyView());
"""


def _harness() -> str:
    text = gear_tab._harness()
    assert text.count(gear_tab._STEP_ANCHOR) == 1 and text.count(gear_tab._VIEW_ANCHOR) == 1
    text = text.replace(gear_tab._VIEW_ANCHOR, _VIEW + gear_tab._VIEW_ANCHOR, 1)
    return text.replace(gear_tab._STEP_ANCHOR, _STEPS.lstrip("\n") + gear_tab._STEP_ANCHOR, 1)


def _drive(folder: Path, scenario: dict[str, Any]) -> dict[str, Any]:
    import subprocess

    folder.mkdir(parents=True, exist_ok=True)
    harness = folder / "m17-03-harness.js"
    harness.write_text(_harness(), encoding="utf-8")
    data = folder / "m17-03-scenario.json"
    data.write_text(json.dumps(scenario), encoding="utf-8")
    done = subprocess.run(
        [_node(), str(harness), str(_TEMPLATES / "page.js"), str(data)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    out: dict[str, Any] = json.loads(done.stdout)
    assert "error" not in out, out["error"]
    assert not out["traps"], out["traps"]
    return out


# ─── the store, and the report the CLI prints for it ─────────────────────────


@pytest.fixture
def store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The user data and config directories for this process, in `tmp_path`
    (on Windows platformdirs does not follow the environment, so the server's
    child cannot be pointed at them; the report is run here instead)."""
    data = tmp_path / "userdata" / "wowlab"
    monkeypatch.setattr(platformdirs, "user_data_path", lambda *a, **k: data)
    monkeypatch.setattr(platformdirs, "user_config_path", lambda *a, **k: tmp_path / "config")
    return data


def _put(root: Path, data: bytes, mtime_ns: int) -> None:
    path = _lab_file(root, NEWER)
    path.write_bytes(data)
    os.utime(path, ns=(mtime_ns, mtime_ns))


def _snap(root: Path, day: int) -> None:
    snapshot.SnapshotStore().create(
        root,
        [f"{FLAVOR}/WTF"],
        flavor_folder=FLAVOR,
        now=datetime(2026, 11, day, 12, 0, 0, tzinfo=UTC),
    )


def _history_json(*, exit_code: int = 0) -> str:
    args = ["char", "history", "--character", NEWER, "--account", ACCOUNT, "--flavor", FLAVOR]
    done = CliRunner().invoke(cli.app, [*args, "--json"])
    assert done.exit_code == exit_code, done.output
    return done.stdout


@pytest.fixture
def several(timed: Path, store: Path) -> dict[str, Any]:
    """Three saves in three snapshots, then the first restored as the live file."""
    for day, (data, ns) in enumerate(((R1, T1), (R2, T2), (R3, T3)), start=1):
        _put(timed, data, ns)
        _snap(timed, day)
    _put(timed, R1, T_LIVE)
    report: dict[str, Any] = json.loads(_history_json())
    assert [r["saved_at_ns"] for r in report["rows"]] == [T1, T2, T3, T_LIVE]
    assert report["rows"][3]["same_bytes_as_ns"] == T1 and report["rows"][3]["live"]
    return report


def _set_history(scenario: dict[str, Any], report: dict[str, Any] | str) -> None:
    text = report if isinstance(report, str) else json.dumps(report)
    for run in scenario["runs"]:
        if run["command"] == HISTORY and run["params"] == _gear_params(NEWER):
            run["stdout"] = text
            return
    raise AssertionError("no history run")


def _scenario(
    server: Any,
    report: dict[str, Any] | str | None = None,
    steps: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    scenario = gear_tab._scenario(
        server, [{"char_tab": True}, {"history": True}, *(steps or [])], [NEWER]
    )
    if report is not None:
        _set_history(scenario, report)
    return scenario


def _spec(row: dict[str, Any]) -> str:
    if row["spec"]["id"] is None:
        return "not recorded"
    return row["spec_name"] or f"spec id {row['spec']['id']}"


def _num(value: Any) -> str:
    return "not recorded" if value is None else str(value)


_MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def _played(ns: int) -> str:
    """A save's day as the page says it ("Nov 12"; the year when not this one)."""
    when = time.localtime(ns // 10**9)
    day = f"{_MONTHS[when.tm_mon - 1]} {when.tm_mday}"
    return day if when.tm_year == time.localtime().tm_year else f"{day}, {when.tm_year}"


MINUS = chr(0x2212)  # the page writes a loss with a minus sign


# ─── several saves ───────────────────────────────────────────────────────────


def test_several_saves_draw_two_charts_and_a_table_cross_capture(
    server: Any, several: dict[str, Any], tmp_path: Path
) -> None:
    out = _drive(tmp_path / "node", _scenario(server, several))
    view = out["steps"][1]
    rows = several["rows"]
    assert view["errors"] == []
    day = lambda ns: _local(ns).split(" ")[0]  # noqa: E731
    assert view["lines"][0] == {
        "cls": "char-count",
        "text": f"4 saves, {day(T1)} to {day(T_LIVE)}. A time is the file's modification time: "
        "when the game wrote it at logout or /reload, or when a restore put it back.",
    }
    # The Timeline (M25-13): one chart of the level and the equipped item
    # level, SVG in the SVG namespace, hidden from screen readers, with no
    # text of its own.
    assert view["history"] == 0, "no chart is left under About this data"
    assert len(view["charts"]) == 1
    chart = view["charts"][0]
    assert chart["ns"] == "http://www.w3.org/2000/svg"
    assert chart["hidden"] == "true" and chart["viewBox"] == "0 0 360 110"
    assert set(chart["tags"]) <= {"polyline", "circle"} and chart["labels"] == []
    levels = [r["level"] for r in rows if r["level"] is not None]
    assert len(chart["dots"]) == len(levels) >= 2
    assert len(chart["lines"]) == 1 and len(chart["ilvlLines"]) == 1
    # One step per save, oldest left, each at the centre of its column of
    # the strip (360 units for 4 saves); a higher value is drawn higher.
    xs = [x for x, _ in chart["dots"]]
    assert xs == [45, 135, 225, 315]
    for (_, y), v in zip(chart["dots"], levels, strict=True):
        assert (y == min(y for _, y in chart["dots"])) == (v == max(levels)), v
    ilvl_known = [r["item_level"] for r in rows if r["item_level"] is not None]
    assert [x for x, _ in chart["ilvlDots"]] == xs[: len(ilvl_known)]
    for (_, y), v in zip(chart["ilvlDots"], ilvl_known, strict=True):
        assert (y == min(y for _, y in chart["ilvlDots"])) == (v == max(ilvl_known)), v
    assert view["legend"] == ["Level", "Equipped item level"]
    assert view["ranges"] == [["Week", "false"], ["Month", "false"], ["All", "true"]]
    assert len(view["slots"]) == 4
    # The figures say it in words: the first and the last save's values.
    ilvls = [r["item_level"] for r in rows if r["item_level"] is not None]
    level_figure = ["Level"]
    if levels[0] == levels[-1]:
        level_figure.append(str(levels[-1]))
    else:
        diff = levels[-1] - levels[0]
        level_figure += [
            f"{levels[0]} → {levels[-1]}",
            ("+" if diff > 0 else MINUS) + str(abs(diff)),
        ]
    ilvl_figure = ["Equipped item level"]
    if ilvls[0] == ilvls[-1]:
        ilvl_figure.append(f"{ilvls[-1]:.1f}")
    else:
        diff = ilvls[-1] - ilvls[0]
        ilvl_figure += [
            f"{ilvls[0]:.1f} → {ilvls[-1]:.1f}",
            ("+" if diff > 0 else MINUS) + f"{abs(diff):.1f}",
        ]
    assert view["figures"] == [level_figure, ilvl_figure]
    assert view["progress"] == [f"4 saves, {_played(T1)} to {_played(T_LIVE)}, one step per save"]
    # The table, under About this data: every value, reachable and labelled.
    table = view["table"]
    assert table["role"] == "region" and table["label"] == "Each save as a table"
    assert table["tabIndex"] == 0
    assert table["caption"] == "Each save, oldest first: the values the Timeline draws"
    assert table["head"] == ["Saved", "Level", "Equipped item level", "Spec", "Held in"]
    assert len(table["rows"]) == 4
    for drawn, row in zip(table["rows"], rows, strict=True):
        assert drawn["scope"] == "row"
        cells = drawn["cells"]
        assert cells[0] == _local(row["saved_at_ns"])
        assert cells[1] == _num(row["level"]) or cells[1].startswith("not recorded")
        if row["item_level"] is not None:
            # One decimal shown; the exact figure in the title.
            assert cells[2] == f"{row['item_level']:.1f}"
            assert drawn["ilvlTitle"] == f"exact: {row['item_level']:g}"
        assert cells[3] == _spec(row) or (row["spec"]["id"] is None and "not recorded" in cells[3])
    assert [r["cells"][4] for r in table["rows"]] == [
        "1 snapshot",
        "1 snapshot",
        "1 snapshot",
        "the game folder",
    ]
    # The restored save is flagged, with the save whose contents it has.
    restored = table["rows"][3]
    assert restored["restored"] == f"{_local(T_LIVE)}, likely restored (same as {_local(T1)})"
    assert restored["title"] == (
        f"Same contents as the save of {_local(T1)}: likely restored, so this time is when it "
        "was put back."
    )
    assert all(not r["title"] for r in table["rows"][:3])


def test_the_changes_are_newest_first_in_player_words_cross_capture(
    server: Any, several: dict[str, Any], tmp_path: Path
) -> None:
    out = _drive(tmp_path / "node", _scenario(server, several))
    view = out["steps"][1]
    rows = several["rows"]
    assert "Changes, newest first" in view["headings"]
    assert [c["when"] for c in view["changes"]] == [_local(r["saved_at_ns"]) for r in rows[::-1]]
    newest, *_, oldest = view["changes"]
    assert newest["items"][0].startswith(f"Same contents as the save of {_local(T1)}")
    assert oldest["items"] == ["The oldest save wowlab has."]
    for drawn, row in zip(view["changes"][:-1], rows[:0:-1], strict=True):
        text = "\n".join(drawn["items"])
        # Every gear change names its slot from the report, never from the page.
        for g in row["gear_changes"]:
            slot = g["slot_name"] or f"slot {g['slot']}"
            assert any(item.startswith(slot + ": ") for item in drawn["items"]), (slot, text)
            for side in (g["before"], g["after"]):
                if side is not None:
                    assert side["name"] in text
        for c in row["currency_changes"]:
            name = c["name"] or f"currency {c['id']}"
            before = "not listed" if c["before"] is None else str(c["before"])
            after = "not listed" if c["after"] is None else str(c["after"])
            assert f"{name}: {before} to {after}" in drawn["items"]
        for reason in (row["gear_not_compared"], row["currencies_not_compared"]):
            if reason is not None:
                assert reason in text
        if row["currency_panel_changed"] is not None:
            assert row["currency_panel_changed"] in drawn["items"]
    # The capture's sequence has gear and level changes to show.
    assert any(r["gear_changes"] for r in rows[1:])
    levels = [r["level"] for r in rows]
    for i in range(1, 4):
        was, now = levels[i - 1], levels[i]
        drawn = view["changes"][3 - i]["items"]
        if was is not None and now is not None and was != now:
            assert f"Level {was} to {now}" in drawn
        else:
            assert not any(item.startswith("Level ") for item in drawn)
    # Saves 1 and 2 record the same values and gear: nothing changed in
    # what both record.
    assert view["changes"][2]["items"] == [
        "No change in what both saves record (level, equipped item level, spec, gear, currencies)."
    ]
    # The report's notes, under their own heading in About this data.
    assert view["notes"] == several["notes"]
    assert "On what these figures are" in view["headings"] and view["summary"] == []


def _upgrade(g: dict[str, Any]) -> bool:
    before, after = g["before"], g["after"]
    if after is None:
        return False
    if before is None:
        return True
    was, now = before["item_level"], after["item_level"]
    return was is not None and now is not None and now > was


def _summary(row: dict[str, Any], prev: dict[str, Any] | None) -> tuple[str, str]:
    """The marker's kind and summary the Timeline gives a save (M25-13),
    from its row and the save before: what the page is graded against."""
    marks: list[tuple[str, str]] = []
    restored = row["same_bytes_as_ns"] is not None
    back_words = "Put back from a backup"
    if restored:
        back_words += f": the save of {_played(row['same_bytes_as_ns'])}"
    items: list[dict[str, Any]] = []
    if prev is None and restored:
        return "restored", f"{_played(row['saved_at_ns'])}: {back_words}"
    if prev is not None:
        gear_changes = row["gear_changes"]
        ups = [g for g in gear_changes if _upgrade(g)]
        items = [g for g in (ups or gear_changes) if g["after"] is not None]
        if gear_changes:
            others = len(gear_changes) - len(ups)

            def n(k: int, one: str, many: str) -> str:
                return f"{k} {one if k == 1 else many}"

            if not ups:
                words = n(len(gear_changes), "gear change", "gear changes")
            elif not others:
                words = n(len(ups), "upgrade", "upgrades")
            else:
                words = (
                    n(len(ups), "upgrade", "upgrades")
                    + ", "
                    + n(others, "other gear change", "other gear changes")
                )
            marks.append(("item" if items else "gear", words))
        was, now = prev["level"], row["level"]
        if was is not None and now is not None and now > was:
            marks.append(("level", f"Reached level {now}"))
        elif was is not None and now is not None and now < was:
            marks.append(("level", f"Down to level {now}"))
        for p in row["profession_changes"]:
            name = p["name"] or f"Skill line {p['skill_line']}"
            if not p.get("listed_after", True):
                continue
            if not p.get("listed_before", True):
                at = f", at {p['after']}" if p["after"] is not None else ""
                marks.append(("profession", f"{name} learned{at}"))
                continue
            parts = []
            if p["before"] is not None and p["after"] is not None and p["after"] > p["before"]:
                parts.append(f"{p['before']} → {p['after']}")
            cap_was, cap_now = p["max_before"], p["max_after"]
            if cap_was is not None and cap_now is not None and cap_now > cap_was:
                parts.append(f"cap {cap_was} → {cap_now}")
            if parts:
                marks.append(("profession", f"{name} " + ", ".join(parts)))

        def spec(spec_id: Any, name: Any) -> str:
            return name if name else f"spec id {spec_id}"

        if row.get("spec_changed_from") is not None:
            was_spec = spec(row["spec_changed_from"], row.get("spec_changed_from_name"))
            marks.append(
                ("talent", f"Spec {was_spec} to {spec(row['spec']['id'], row['spec_name'])}")
            )
        elif row["talents_changed"] is True:
            marks.append(("talent", "Talents changed"))
        if restored:
            kinds = {k for k, _ in marks}
            back = []
            if "level" in kinds:
                back.append(f"level {now}")
            if kinds & {"item", "gear"}:
                back.append("gear")
            if "profession" in kinds:
                back.append("professions")
            if "talent" in kinds:
                back.append(
                    "spec and talents" if row.get("spec_changed_from") is not None else "talents"
                )
            text = f"{_played(row['saved_at_ns'])}: {back_words}"
            if back:
                text += " · " + ", ".join(back) + " as in that save"
            return "restored", text
    order = ["item", "level", "profession", "talent", "gear"]
    marks.sort(key=lambda m: order.index(m[0]))
    if not marks:
        return "", ""
    text = f"{_played(row['saved_at_ns'])}: " + " · ".join(w for _, w in marks)
    names = [g["after"]["name"] for g in items[:3]]
    if names:
        text += ": " + ", ".join(names)
        if len(items) > 3:
            text += f" and {len(items) - 3} more"
    return marks[0][0], text


def test_each_save_that_changed_something_has_a_marker_cross_capture(
    server: Any, several: dict[str, Any], tmp_path: Path
) -> None:
    """M25-13: one column per save, oldest first; a save that changed
    something has a marker button named by its summary (the day, then what
    changed: the level reached, the upgrades counted, at most three item
    names and "and N more"); no slot, id or file time in it. Hovering or
    focusing a marker says the summary in the line under the strip, with
    the item names in their quality colour."""
    out = _drive(tmp_path / "node", _scenario(server, several))
    view = out["steps"][1]
    rows = several["rows"]
    assert len(view["slots"]) == len(rows)
    for slot, row, prev in zip(view["slots"], rows, [None, *rows[:-1]], strict=True):
        kind, text = _summary(row, prev)
        if not kind:
            assert slot is None
            continue
        assert slot is not None
        assert slot["title"] == slot["label"] == text
        assert slot["cls"].split() == ["timeline-mark", f"mark-{kind}"]
        assert slot["expanded"] == "false"
        assert "slot" not in text.lower() and "WowLab.lua" not in text
    # The captured sequence has an item put on, a level up and a restore.
    assert any(s and "mark-item" in s["cls"] for s in view["slots"])
    assert any(s and "Reached level" in s["title"] for s in view["slots"])
    assert any(s and "Put back from a backup" in s["title"] for s in view["slots"])
    marked = [(i, s) for i, s in enumerate(view["slots"]) if s]
    assert len(marked) >= 2
    hovers = [{"mark": 0, "event": "mouseenter"}, {"mark": 1, "event": "focus"}]
    out = _drive(tmp_path / "node-hover", _scenario(server, several, hovers))
    for step, (at, slot) in zip(out["steps"][2:], marked, strict=False):
        [hover] = step["hover"]
        # No live region (the marker's own name says it when focused).
        assert hover["role"] is None and hover["text"] == slot["title"]
        row = rows[at]
        ups = [g for g in row["gear_changes"] if _upgrade(g)]
        named = [g for g in (ups or row["gear_changes"]) if g["after"] is not None][:3]
        if row["same_bytes_as_ns"] is not None:
            named = []  # a restore names no item: they came back with it
        assert [n for n, _ in hover["items"]] == [g["after"]["name"] for g in named]
        for (_, cls), g in zip(hover["items"], named, strict=True):
            colour = gear.colour_class(g["after"]["link"].split("|H")[0][2:])
            assert cls.split() == ["item-name", colour]
    assert any(step["hover"][0]["items"] for step in out["steps"][2:]), "an item is named"


_HEAD = re.compile(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2} ")


def _text_blocks(text: str) -> dict[str, list[str]]:
    """`char history`'s text output as each save's head line and the lines
    under it, without their indent."""
    blocks: dict[str, list[str]] = {}
    head: str | None = None
    for line in text.splitlines():
        if _HEAD.match(line):
            head = line
            blocks[head] = []
        elif head is not None and line.startswith("  "):
            blocks[head].append(line[2:])
        else:
            head = None
    return blocks


def test_a_click_opens_the_saves_changes_as_char_history_prints_them_cross_capture(
    server: Any, several: dict[str, Any], tmp_path: Path
) -> None:
    """M25-13: clicking a marker opens that save's changes under the strip,
    in `char history`'s own text for that save, head line and every line
    under it; the same marker again, or Close, closes it."""
    args = ["char", "history", "--character", NEWER, "--account", ACCOUNT, "--flavor", FLAVOR]
    done = CliRunner().invoke(cli.app, args)
    assert done.exit_code == 0, done.output
    blocks = _text_blocks(done.stdout)
    rows = several["rows"]
    assert len(blocks) == len(rows)
    out = _drive(tmp_path / "node", _scenario(server, several))
    marked = [i for i, s in enumerate(out["steps"][1]["slots"]) if s]
    assert len(marked) >= 2
    steps: list[dict[str, Any]] = [{"mark": n} for n in range(len(marked))]
    steps += [{"mark": len(marked) - 1}, {"mark": 0}, {"close": True}]
    out = _drive(tmp_path / "node-open", _scenario(server, several, steps))
    for n, at in enumerate(marked):
        view = out["steps"][2 + n]
        [diff] = view["diff"]
        [head] = [h for h in blocks if h.startswith(_local(rows[at]["saved_at_ns"]) + " ")]
        assert diff["head"] == head
        assert diff["lines"] == blocks[head] and diff["lines"]
        assert [s["expanded"] for s in view["slots"] if s] == [
            "true" if i == n else "false" for i in range(len(marked))
        ]
    # The same marker again closes it; Close closes the one open.
    assert out["steps"][2 + len(marked)]["diff"] == []
    assert out["steps"][3 + len(marked)]["diff"] != []
    assert out["steps"][4 + len(marked)]["diff"] == []


def test_a_constructed_history_with_every_kind_of_marker_constructed(
    server: Any, several: dict[str, Any], tmp_path: Path
) -> None:
    """Constructed from the real report: the second save given a profession
    skill up and one learned, the third a talent change alone, and the item
    the newest save put on an icon and a level up. Each kind has its marker:
    the item its icon, the others a glyph."""
    report = json.loads(json.dumps(several))
    rows = report["rows"]
    rows[1]["profession_changes"] = [
        {
            "skill_line": 186,
            "name": "Mining",
            "before": 40,
            "after": 52,
            "max_before": 75,
            "max_after": 75,
        },
        {
            "skill_line": 129,
            "name": None,
            "before": None,
            "after": 1,
            "max_before": None,
            "max_after": 75,
            "listed_before": False,
            "listed_after": True,
        },
    ]
    rows[1]["professions_not_compared"] = None
    rows[1]["profession_changes"].append(
        {
            "skill_line": 182,
            "name": "Herbalism",
            "before": 75,
            "after": 75,
            "max_before": 75,
            "max_after": 150,
            "listed_before": True,
            "listed_after": True,
        }
    )
    third = rows[2]
    assert third["gear_changes"], "the third save puts items on"
    put_on = next(g["after"] for g in third["gear_changes"] if g["after"] is not None)
    icon = "https://wow.zamimg.com/images/wow/icons/medium/inv_belt_04.jpg"
    report["item_icons"] = [{"item_id": put_on["item_id"], "url": icon}]
    newest = rows[3]
    assert newest["same_bytes_as_ns"] is not None and newest["gear_changes"]
    out = _drive(tmp_path / "node", _scenario(server, report))
    slots = out["steps"][1]["slots"]
    assert slots[0] is None
    assert slots[1]["cls"] == "timeline-mark mark-profession"
    assert slots[1]["title"] == (
        f"{_played(rows[1]['saved_at_ns'])}: Mining 40 → 52 · Skill line 129 learned, at 1"
        " · Herbalism cap 75 → 150"
    )
    assert slots[1]["text"] == "⚒" and slots[1]["img"] is None
    # An item put on: its icon.
    assert slots[2]["cls"] == "timeline-mark mark-item"
    assert slots[2]["img"] == icon and slots[2]["pic"] and slots[2]["text"] == ""
    assert icon in out["images"]
    # A restore comes first: its glyph, and what came back with it is not
    # called an upgrade or a level change.
    assert slots[3]["cls"] == "timeline-mark mark-restored" and slots[3]["text"] == "↺"
    assert slots[3]["img"] is None
    assert slots[3]["title"] == _summary(newest, rows[2])[1]
    assert slots[3]["title"].startswith(
        f"{_played(newest['saved_at_ns'])}: Put back from a backup: the save of "
        f"{_played(rows[0]['saved_at_ns'])} · "
    )
    assert "as in that save" in slots[3]["title"]
    for word in ("upgrade", "Down to level", "Reached level"):
        assert word not in slots[3]["title"], word
    # A talent change alone, a spec switch, and a level up alone, each its glyph.
    third["gear_changes"] = []
    third["level"] = rows[1]["level"]
    third["talents_changed"] = True
    newest["gear_changes"] = []
    newest["same_bytes_as_ns"] = None
    newest["talents_changed"] = False
    newest["profession_changes"] = []
    newest["level"] = (third["level"] or 0) + 1
    out = _drive(tmp_path / "node-level", _scenario(server, report))
    slots = out["steps"][1]["slots"]
    assert slots[2]["cls"] == "timeline-mark mark-talent" and slots[2]["text"] == "✦"
    assert slots[2]["title"] == f"{_played(rows[2]['saved_at_ns'])}: Talents changed"
    assert slots[3]["cls"] == "timeline-mark mark-level" and slots[3]["text"] == "▲"
    assert slots[3]["title"] == f"{_played(newest['saved_at_ns'])}: Reached level {newest['level']}"
    third["talents_changed"] = True
    third["spec_changed_from"] = 1489
    third["spec_changed_from_name"] = "Affliction"
    third["spec_name"] = "Demonology"
    out = _drive(tmp_path / "node-spec", _scenario(server, report))
    spec = out["steps"][1]["slots"][2]
    assert spec["cls"] == "timeline-mark mark-talent"
    assert spec["title"] == f"{_played(rows[2]['saved_at_ns'])}: Spec Affliction to Demonology"


def test_the_range_keeps_the_saves_of_the_last_week_or_month_constructed(
    server: Any, several: dict[str, Any], tmp_path: Path
) -> None:
    """Constructed from the real report: the saves moved to 60, 20, 3 and 0
    days before the newest. Week keeps the last two, Month the last three,
    All every one; the figures, the chart and the strip follow, and each
    save is still compared with the save before it in the whole history."""
    report = json.loads(json.dumps(several))
    rows = report["rows"]
    newest = rows[-1]["saved_at_ns"]
    for row, text, days in zip(rows, report["texts"], (60, 20, 3, 0), strict=True):
        row["saved_at_ns"] = text["saved_at_ns"] = newest - days * DAY
    rows[3]["same_bytes_as_ns"] = rows[0]["saved_at_ns"]
    steps = [{"range": "Week"}, {"range": "Month"}, {"range": "All"}]
    out = _drive(tmp_path / "node", _scenario(server, report, steps))
    every, week, month, again = out["steps"][1:5]
    assert [len(v["slots"]) for v in (every, week, month, again)] == [4, 2, 3, 4]
    assert week["ranges"] == [["Week", "true"], ["Month", "false"], ["All", "false"]]
    assert month["ranges"] == [["Week", "false"], ["Month", "true"], ["All", "false"]]
    assert again["slots"] == every["slots"] and again["charts"] == every["charts"]
    # The week's first save is compared with the save before it, outside
    # the range: its marker is the one All gives it.
    assert week["slots"] == every["slots"][2:]
    assert month["slots"] == every["slots"][1:]
    assert len(week["charts"][0]["dots"]) == 2
    was, now = rows[2]["level"], rows[3]["level"]
    assert week["figures"][0][:2] == (
        ["Level", f"{was} → {now}"] if was != now else ["Level", str(now)]
    )
    assert week["progress"][-1] == (
        f"2 saves, {_played(rows[2]['saved_at_ns'])} to {_played(rows[3]['saved_at_ns'])}, "
        "one step per save"
    )


# ─── zero and one save ───────────────────────────────────────────────────────

# M18-03: Take a backup now moved from the Account tab to the Backups section.
_FEW = (
    "History appears once there are two different saves of this character (the file in the game "
    "folder counts as one). The game saves it when you log out or type /reload; take a backup "
    "after you log out or /reload (Take a backup now under Backups, or wowlab snap create); "
    "a backup taken while you are still playing keeps the save from before."
)


def test_one_save_says_what_makes_history_appear(
    server: Any, timed: Path, store: Path, tmp_path: Path
) -> None:
    """An empty store: the file in the install alone."""
    report = json.loads(_history_json())
    assert len(report["rows"]) == 1
    scenario = _scenario(server, report)
    out = _drive(tmp_path / "node", scenario)
    view = out["steps"][1]
    assert [line["text"] for line in view["lines"]] == [
        f"One save of this character so far, written {_local(NEWER_NS)}.",
        _FEW,
    ]
    assert view["charts"] == [] and view["changes"] == []
    # M25-13: the Timeline gives the figures and says what makes history
    # appear; no range, no marker.
    assert view["ranges"] == [] and view["slots"] == [] and view["diff"] == []
    assert view["progress"] == [
        "One save so far. Take a backup after you next log out, and the change shows here."
    ]
    assert len(view["table"]["rows"]) == 1
    assert view["table"]["rows"][0]["cells"][4] == "the game folder"
    assert view["errors"] == [] and view["status"] == ""


def test_no_save_that_can_be_read_shows_why_constructed(
    server: Any, timed: Path, store: Path, tmp_path: Path
) -> None:
    """Constructed: the picked character's file replaced, after the list was
    read, by text that is not a lab record. `char history` exits 1 and still
    prints its report, which the panel draws: no save, the advice, and the
    copy it could not read with the reason."""
    scenario = gear_tab._scenario(server, [{"char_tab": True}, {"history": True}], [NEWER])
    path = _lab_file(timed, NEWER)
    path.write_bytes(b"m17-03 constructed: not a lab record\n")
    os.utime(path, ns=(NEWER_NS, NEWER_NS))
    text = _history_json(exit_code=1)
    report = json.loads(text)
    assert report["rows"] == [] and len(report["unreadable"]) == 1
    scenario["held"].append(
        {
            "command": HISTORY,
            "params": _gear_params(NEWER),
            "reply": {
                "exit_code": 1,
                "timed_out": False,
                "truncated": False,
                "stdout": text,
                "stderr": "",
            },
        }
    )
    out = _drive(tmp_path / "node", scenario)
    view = out["steps"][1]
    assert [line["text"] for line in view["lines"]] == [
        "No save of this character could be read.",
        _FEW,
    ]
    assert view["table"] is None and view["charts"] == []
    assert view["slots"] == [] and view["ranges"] == []
    assert view["progress"] == [
        "No save of this character could be read. About this data says why."
    ]
    assert view["headings"][:1] == ["Could not read 1 copy"]
    assert view["missing"] == [
        [f"the file in the game folder: {report['unreadable'][0]['reason']}"]
    ]


# ─── errors and hostile text ─────────────────────────────────────────────────


def test_a_refused_or_failed_history_run_shows_the_cli_text_constructed(
    server: Any, timed: Path, tmp_path: Path
) -> None:
    for reply, refused, shown in (
        ({"error": "busy"}, True, "The server refused this request: busy"),
        (
            {
                "exit_code": 2,
                "timed_out": False,
                "truncated": False,
                "stdout": "",
                "stderr": "wowlab: m17-03 constructed failure\n",
            },
            False,
            "wowlab: m17-03 constructed failure",
        ),
    ):
        scenario = _scenario(server)
        scenario["held"].append(
            {"command": HISTORY, "params": _gear_params(NEWER), "reply": reply, "refused": refused}
        )
        out = _drive(tmp_path / f"node-{refused}", scenario)
        view = out["steps"][1]
        assert view["errors"] == [shown]
        # The other panels are drawn all the same.
        assert view["gearRows"] == 19 and view["status"] == ""


def test_hostile_report_text_draws_as_text_constructed(
    server: Any, several: dict[str, Any], tmp_path: Path
) -> None:
    """Constructed: names, reasons and values in the report replaced with
    markup, control characters and values of the wrong type."""
    report = json.loads(json.dumps(several))
    rows = report["rows"]
    changed = next(r for r in rows if r["gear_changes"])
    g = changed["gear_changes"][0]
    g["slot_name"] = "<script>x</script>"
    if g["after"] is not None:
        g["after"]["name"] = IMG + RLO
    rows[1]["spec_name"] = IMG
    rows[1]["spec"]["id"] = 7
    rows[2]["level"] = "<b>12</b>"
    rows[2]["level_absent"] = "<i>why</i>" + RLO
    rows[0]["item_level"] = "NaN"
    rows[1]["currency_panel_changed"] = "<a href=x>panel</a>"
    report["unreadable"] = [
        {
            "where": "snapshot",
            "snapshot_id": "<img>",
            "created_at": None,
            "saved_at_ns": None,
            "reason": RLO + "bad",
        }
    ]
    out = _drive(tmp_path / "node", _scenario(server, report))
    view = out["steps"][1]
    text = view["text"]
    assert "<script>x</script>: " in text
    assert IMG in text and RLO not in text and "⟨U+202E⟩" in text
    assert view["table"]["rows"][2]["cells"][1] == "not recorded: <i>why</i>⟨U+202E⟩"
    assert view["table"]["rows"][0]["cells"][2] == "not recorded"
    assert view["table"]["rows"][1]["cells"][3] == IMG
    assert "<a href=x>panel</a>" in view["changes"][2]["items"]
    assert view["missing"] == [["snapshot <img>: ⟨U+202E⟩bad"]]
    # The level chart draws only the values that are numbers.
    known = [r["level"] for r in rows if isinstance(r["level"], int)]
    assert len(view["charts"][0]["dots"]) == len(known)
    # The Timeline holds no control character either, in its text or in a
    # marker's name.
    assert RLO not in view["timelineText"] and RLO not in json.dumps(
        view["slots"], ensure_ascii=False
    )
    assert any(s and IMG + "⟨U+202E⟩" in s["title"] for s in view["slots"])


# ─── the script ──────────────────────────────────────────────────────────────


def _section() -> str:
    whole = (_TEMPLATES / "page.js").read_text(encoding="utf-8")
    start = whole.index("// ─── the history panel (M17-03")
    return whole[start : whole.index("// ─── the looks tab (M14-04", start)]


def test_the_panel_runs_only_char_history_and_holds_no_game_table() -> None:
    script = _section()
    runs = re.findall(r"runJson\(\s*(\[[^\]]*\])", script)
    assert runs == ['["char", "history"]']
    # Every slot, item, spec and currency name is the report's.
    assert "slot_name" in script and "spec_name" in script
    for word in ("snap create", "restore", "undo"):
        assert f'runJson(["{word}' not in script


def test_gear_changes_are_worded_as_the_cli_words_them_cross_capture(
    server: Any, several: dict[str, Any], tmp_path: Path
) -> None:
    """Constructed from the real report: one change made another instance of
    the same item id (bonus ids, and its item level), one the same instance
    at another item level, and a level only one save records."""
    report = json.loads(json.dumps(several))
    row = next(r for r in report["rows"] if len(r["gear_changes"]) >= 2)
    at = report["rows"].index(row)
    first, second = row["gear_changes"][:2]
    for g in (first, second):
        assert g["before"] is not None
        if g["after"] is None:
            g["after"] = dict(g["before"])
    first["after"]["item_level"] = (first["before"]["item_level"] or 0) + 3
    first["differs"] = ["bonus ids", "item level"]
    second["after"]["name"] = second["before"]["name"]
    second["after"]["item_level"] = (second["before"]["item_level"] or 0) + 1
    second["differs"] = ["item level"]
    row["level"] = None
    out = _drive(tmp_path / "node", _scenario(server, report))
    items = out["steps"][1]["changes"][len(report["rows"]) - 1 - at]["items"]

    def item(side: dict[str, Any]) -> str:
        return f"{side['name']} (item level {side['item_level']})"

    b, a = first["before"], first["after"]
    assert (
        f"{first['slot_name']}: {item(a)}, same item id, a different instance (bonus ids); "
        f"before: {item(b)}; item level {b['item_level']} to {a['item_level']} (the client's "
        "figure)"
    ) in items
    b, a = second["before"], second["after"]
    assert (
        f"{second['slot_name']}: {a['name']}, same instance, item level {b['item_level']} to "
        f"{a['item_level']} (the client's figure)"
    ) in items
    assert "Level: not recorded in one of the two saves." in items
    assert not any("the same item with" in i for i in items)


def test_no_change_names_only_what_was_compared_constructed(
    server: Any, several: dict[str, Any], tmp_path: Path
) -> None:
    """Constructed from the real report: saves 1 and 2 record the same
    values. With gear not compared and the second save's level not recorded,
    the no-change sentence names neither; with nothing compared at all, it
    is not said."""
    report = json.loads(json.dumps(several))
    second = report["rows"][1]
    assert second["gear_changes"] == [] and second["currency_changes"] == []
    second["gear_not_compared"] = "m17-03 constructed: not compared"
    second["level"] = None
    out = _drive(tmp_path / "node", _scenario(server, report))
    assert out["steps"][1]["changes"][2]["items"] == [
        "Level: not recorded in one of the two saves.",
        "Gear not compared: m17-03 constructed: not compared",
        "No change in what both saves record (equipped item level, spec, currencies).",
    ]
    for row in report["rows"][:2]:
        row["item_level"] = None
        row["spec"]["id"] = None
        row["level"] = None
    second["currencies_not_compared"] = "m17-03 constructed: none listed"
    out = _drive(tmp_path / "node-none", _scenario(server, report))
    items = out["steps"][1]["changes"][2]["items"]
    assert items == [
        "Gear not compared: m17-03 constructed: not compared",
        "Currencies not compared: m17-03 constructed: none listed",
    ]


def test_levels_that_round_alike_are_shown_exactly_constructed(
    server: Any, several: dict[str, Any], tmp_path: Path
) -> None:
    """Constructed: two equipped item levels that read 8.2 to one decimal
    but differ are written exactly in the change and on the Progress card."""
    report = json.loads(json.dumps(several))
    for row, value in zip(report["rows"], (8.1875, 8.2, 8.2, 8.2), strict=True):
        row["item_level"] = value
    out = _drive(tmp_path / "node", _scenario(server, report))
    view = out["steps"][1]
    assert view["figures"][1] == ["Equipped item level", "8.1875 → 8.2", "+0.0125"]
    assert "Equipped item level 8.1875 to 8.2 (the client's figure)" in view["changes"][2]["items"]
