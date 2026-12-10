"""Pictures in `wowlab ui` (M22-10, ADR-0040 (1)): item icons on the gear
rows and the twink candidates, from Wowhead's icon CDN, and a portrait on a
crew row whose player has a saved Blizzard profile, from Blizzard's render
host.

The server: the CSP's `img-src` gains exactly the two picture origins and
every other directive is byte for byte what it was; the command list
carries the two origins (`image_origins`), so the page names none.

The page is driven under Node with the harnesses of `test_ui_twink.py`
(the Character tab: that of `test_ui_character_page.py` and the modules
before it) and `test_ui_crew.py`, fed what the real CLI printed through
the real server for the captures those modules use (`constructed`, L8, as
they say). The stand-in DOM records every picture address the page sets
(`images`) and traps one that is not on a served picture origin. The game
tables of 1.60.1.70888 are the wago.tools recordings under
`fixtures/wago/`, put into the server's stand-in data folder before the
runs. Cases labelled `constructed` edit a real report before the page
reads it (hostile addresses), serve a hostile list of origins, or save a
Blizzard profile with an invented portrait address. Nothing reads or
writes a real install, and nothing is requested from either host: the
stand-in DOM loads no picture.
"""

# ruff: noqa: F811 - `tables` and `crew_at` are imported fixtures, requested by name

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import platformdirs
import pytest
import test_ui_account as hub_tab
import test_ui_crew as crew_tab
import test_ui_explorer as first_stage
import test_ui_home as home_tab
import test_ui_twink as twink_tab
from test_ui_confirm import _commands
from test_ui_crew import crew_at  # noqa: F401 - the fixture
from test_ui_explorer import _node, _page_ids
from test_ui_twink import tables  # noqa: F401 - the fixture

from wowlab_core import bnet, pictures, ui

sys.path.insert(0, str(Path(__file__).resolve().parent / "parser"))

from _crew_build import FLAVOR, KEY_A, KEY_B, book, player

both = twink_tab.both
home = twink_tab.home
server = twink_tab.server
GEAR = ["char", "gear"]
PARAMS = twink_tab.PARAMS
TWINK = twink_tab.TWINK
_TEMPLATES = Path(ui.__file__).resolve().parent / "templates"
ICON = "https://wow.zamimg.com"
RENDER = "https://render.worldofwarcraft.com"
AVATAR = RENDER + "/us/character/forever/12/345678-avatar.jpg"

# The policy as it was before M22-10, its hashed sources taken out (since
# M25-16 `script-src` also names the import map and the vendored three.js
# files, test_ui_viewer.py: nine hashes; since M25-43 `connect-src` and
# `img-src` also name `blob:`, ADR-0034's amendment of 2026-12-07).
_BEFORE = (
    "default-src 'none'; script-src <hash> <hash> <hash> <hash> <hash> <hash> <hash> <hash> <hash>; style-src <hash> <hash>; "
    "font-src data:; connect-src 'self' blob:; img-src 'self' blob:; frame-ancestors 'none'; "
    "base-uri 'none'; form-action 'none'"
)

# Each is refused by the page's check (constructed): another origin, the
# other kind's origin, no https, a user name, a port, a query, a fragment,
# a path the parser rewrites, a scheme that runs or embeds, and not a string.
HOSTILE = [
    "https://evil.example/images/wow/icons/medium/inv_sword_04.jpg",
    "https://wow.zamimg.com.evil.example/x.jpg",
    RENDER + "/images/wow/icons/medium/inv_sword_04.jpg",
    "http://wow.zamimg.com/images/wow/icons/medium/inv_sword_04.jpg",
    "https://user@wow.zamimg.com/images/wow/icons/medium/inv_sword_04.jpg",
    "https://wow.zamimg.com:8443/images/wow/icons/medium/inv_sword_04.jpg",
    ICON + "/images/wow/icons/medium/inv_sword_04.jpg?track=1",
    ICON + "/images/wow/icons/medium/inv_sword_04.jpg#x",
    ICON + "/images/wow/icons/medium/inv_sword_04.jpg?",
    ICON + "/images/wow/icons/medium/inv_sword_04.jpg#",
    ICON + "/images/wow/icons/medium/../../../x.jpg",
    ICON + "/images/wow/icons/medium/inv sword.jpg",
    ICON + "/images/wow/icons/medium/inv_swörd.jpg",
    "javascript:alert(1)",
    "data:image/png;base64,iVBORw0KGgo=",
    "//wow.zamimg.com/images/wow/icons/medium/inv_sword_04.jpg",
    "/api/run",
    42,
]

_VIEW = r"""
function pictureView() {
  const where = {};
  for (const id of ["char-gear", "char-twink", "crew-table"]) {
    if (!ids[id]) continue;
    where[id] = ids[id].all().filter((e) => has(e, "pic")).map((box) => ({
      cls: box.className,
      lead: box.parentElement ? box.parentElement.className : null,
      imgs: box.children.filter((c) => c.tagName === "img").map((img) => ({
        src: img.src === undefined ? null : String(img.src), hidden: img.hidden, alt: img.alt,
        referrer: img.referrerPolicy, loading: img.loading,
        listens: Object.keys(img.listeners) })),
      others: box.children.filter((c) => c.tagName !== "img").length }));
  }
  return where;
}
"""

_STEPS = r"""
      } else if (step.pictures !== undefined) {
        // "break": every picture fails to load, as with no network.
        if (step.pictures === "break") {
          for (const img of everywhere().filter((e) => e.tagName === "img")) img.fire("error");
        }
        out.steps.push({ pictures: pictureView() });
"""


def _harness() -> str:
    text = twink_tab._harness()
    assert text.count(home_tab._ANCHOR) == 1 and text.count(home_tab._VIEW_ANCHOR) == 1
    text = text.replace(home_tab._VIEW_ANCHOR, _VIEW + home_tab._VIEW_ANCHOR, 1)
    return text.replace(home_tab._ANCHOR, _STEPS.lstrip("\n") + home_tab._ANCHOR, 1)


def _drive(folder: Path, scenario: dict[str, Any]) -> dict[str, Any]:
    original = hub_tab._harness
    hub_tab._harness = _harness
    try:
        return hub_tab._drive(folder, scenario)
    finally:
        hub_tab._harness = original


def _views(out: dict[str, Any]) -> list[dict[str, Any]]:
    return [s["pictures"] for s in out["steps"] if "pictures" in s]


def _gear(scenario: dict[str, Any]) -> dict[str, Any]:
    [run] = [r for r in scenario["runs"] if r["command"] == GEAR and r["params"] == PARAMS]
    report: dict[str, Any] = json.loads(run["stdout"])
    return report


def _edit_gear(scenario: dict[str, Any], report: dict[str, Any]) -> None:
    for run in scenario["runs"]:
        if run["command"] == GEAR and run["params"] == PARAMS:
            run["stdout"] = json.dumps(report)


def _edit_twink(scenario: dict[str, Any], report: dict[str, Any]) -> None:
    twink_tab._twink_run(scenario)["stdout"] = json.dumps(report)


# ─── the server ──────────────────────────────────────────────────────────────


def test_the_csp_adds_exactly_the_two_picture_hosts_to_img_src(server: Any) -> None:
    csp = first_stage._page(server).headers["Content-Security-Policy"]
    shape = re.sub(r"'sha256-[A-Za-z0-9+/=]+'", "<hash>", csp)
    img = f"img-src 'self' {ICON} {RENDER} blob:"
    assert shape == _BEFORE.replace("img-src 'self' blob:", img)
    # Every other directive is byte for byte the one before, in its place.
    before = _BEFORE.split("; ")
    now = shape.split("; ")
    assert len(now) == len(before)
    assert [d for d in now if not d.startswith("img-src ")] == [
        d for d in before if not d.startswith("img-src ")
    ]
    assert [d for d in now if d.startswith("img-src ")] == [img]
    assert csp == ui._shell()[1]
    # The two hosts appear nowhere else in the policy.
    assert csp.count(ICON) == 1 and csp.count(RENDER) == 1


def test_every_reply_carries_the_same_policy(server: Any) -> None:
    # Refusals and errors too (test_ui_server.py grades every reply's policy).
    page = first_stage._page(server).headers["Content-Security-Policy"]
    missing = first_stage._send(server, "GET", "/no-such-path")
    assert missing.status >= 400
    assert missing.headers["Content-Security-Policy"] == page


def test_the_command_list_carries_the_picture_origins(server: Any) -> None:
    served = first_stage._send(server, "GET", "/api/commands").json()
    assert served["image_origins"] == {"icon": ICON, "portrait": RENDER}
    assert served["image_origins"] == dict(pictures.ORIGINS)
    script = (_TEMPLATES / "page.js").read_text(encoding="utf-8")
    assert "zamimg" not in script and "worldofwarcraft" not in script


def test_the_boxes_have_a_fixed_size() -> None:
    css = (_TEMPLATES / "page.css").read_text(encoding="utf-8")

    def rule(selector: str) -> str:
        found = re.search(r"^" + re.escape(selector) + r" \{([^}]*)\}", css, re.MULTILINE)
        assert found is not None, selector
        return found.group(1)

    box = rule(".pic")
    assert "width: 32px" in box and "height: 32px" in box and "flex: none" in box
    assert "overflow: hidden" in box and "box-sizing: border-box" in box
    portrait = rule(".pic-portrait")
    assert "width: 28px" in portrait and "height: 28px" in portrait
    img = rule(".pic img")
    assert "width: 100%" in img and "height: 100%" in img
    assert "url(" not in css.lower().replace("url(data:", "")


def test_the_script_sets_a_picture_only_through_its_check() -> None:
    script = (_TEMPLATES / "page.js").read_text(encoding="utf-8")
    # The other `.src`s are the art sink (M23-11), graded in test_ui_art_page.py,
    # and the site icons' (M25-05), graded in test_ui_site_icons.py.
    assert script.count(".src = ") == 3 and script.count("img.src = checked;") == 1
    assert script.count("img.src = address;") == 1
    assert script.count("img.src = path;") == 1
    assert script.count("function pointImage(img, checked) {") == 1
    assert script.count("pointImage(") == 2  # the helper and its one call
    call = script.index("pointImage(img, checked);")
    check = script.rindex("const checked = imageAddress(value, kind);", 0, call)
    assert "if (checked === null) return null;" in script[check:call]
    # M25-03: the picture is made in one place, for a row's box and for the
    # character banner's portrait alike.
    assert script.count("checkedImage(") == 3  # the helper and its two calls
    assert script.count('make("img")') == 2  # this one and the art box's (M23-11)
    assert 'img.referrerPolicy = "no-referrer";' in script
    assert "srcset" not in script and "new Image" not in script


# ─── the page: gear rows and twink candidates ────────────────────────────────


def test_gear_rows_and_twink_candidates_show_their_icons(
    server: Any, both: Path, tables: Path, tmp_path: Path
) -> None:
    scenario = twink_tab._scenario(server, [{"twink": "show"}, {"pictures": True}])
    gear = _gear(scenario)
    assert gear["icons_absent"] is None and gear["item_icons"]
    panel = twink_tab._report(scenario)["twink"]
    out = _drive(tmp_path / "node", scenario)
    [view] = _views(out)
    rows = gear["slots"] + gear["empty_slots"]
    boxes = view["char-gear"]
    # One box for every row, filled or empty, each the same fixed box.
    assert len(boxes) == len(rows)
    # Since M25-06 each box fills its slot's square on the paperdoll: the
    # button of a filled slot, the outline of an empty one.
    assert {b["cls"] for b in boxes} == {"pic"}
    assert {b["lead"].split()[0] for b in boxes} <= {"gear-more", "gear-tile"}
    assert all(b["others"] == 0 for b in boxes)
    shown = [b["imgs"][0]["src"] for b in boxes if b["imgs"]]
    assert sorted(shown) == sorted(i["url"] for i in gear["item_icons"])
    for b in boxes:
        for img in b["imgs"]:
            assert img["alt"] == "" and img["referrer"] == "no-referrer"
            assert img["loading"] == "lazy" and img["listens"] == ["error"]
            assert img["hidden"] is False
    # The twink candidates: each its own icon, in the panel's order.
    candidates = [c for s in panel["slots"] for c in s["candidates"]]
    twink_boxes = view["char-twink"]
    assert len(twink_boxes) == len(candidates) and candidates
    assert [b["imgs"][0]["src"] if b["imgs"] else None for b in twink_boxes] == [
        c["icon"] for c in candidates
    ]
    assert all(c["icon"] for c in candidates)
    # Every picture asked for is on the icon CDN; nothing else was asked.
    assert out["images"] and all(u.startswith(ICON + "/") for u in out["images"])
    assert set(out["images"]) == set(shown) | {c["icon"] for c in candidates}
    assert all(r["url"].startswith(("/api/commands", "/api/run")) for r in out["requests"])


def test_with_no_network_every_box_stays_and_nothing_moves(
    server: Any, both: Path, tables: Path, tmp_path: Path
) -> None:
    steps = [{"twink": "show"}, {"pictures": True}, {"pictures": "break"}]
    scenario = twink_tab._scenario(server, steps)
    out = _drive(tmp_path / "node", scenario)
    loaded, broken = _views(out)
    for where in ("char-gear", "char-twink"):
        assert len(broken[where]) == len(loaded[where]) > 0
        for before, after in zip(loaded[where], broken[where], strict=True):
            # The same box, of the same class, with the same picture in it,
            # now hidden: the row keeps its layout.
            assert after["cls"] == before["cls"] and after["lead"] == before["lead"]
            assert [i["src"] for i in after["imgs"]] == [i["src"] for i in before["imgs"]]
            assert all(i["hidden"] is True for i in after["imgs"])
    # The rows' words are all still there.
    assert twink_tab._twink_steps(out)[0]["slots"]


def test_without_the_icon_tables_the_page_draws_empty_boxes(
    server: Any, both: Path, tmp_path: Path
) -> None:
    scenario = twink_tab._scenario(server, [{"pictures": True}])
    gear = _gear(scenario)
    assert gear["item_icons"] == [] and "not downloaded" in gear["icons_absent"]
    out = _drive(tmp_path / "node", scenario)
    [view] = _views(out)
    boxes = view["char-gear"]
    assert len(boxes) == len(gear["slots"]) + len(gear["empty_slots"])
    assert all(b["cls"] == "pic" and b["imgs"] == [] for b in boxes)
    assert out["images"] == []


def test_hostile_addresses_get_an_empty_box_constructed(
    server: Any, both: Path, tables: Path, tmp_path: Path
) -> None:
    scenario = twink_tab._scenario(server, [{"twink": "show"}, {"pictures": True}])
    gear = _gear(scenario)
    gear["item_icons"] = [
        {"slot": s["slot"], "url": HOSTILE[n % len(HOSTILE)]} for n, s in enumerate(gear["slots"])
    ]
    _edit_gear(scenario, gear)
    report = twink_tab._report(scenario)
    at = 0
    for s in report["twink"]["slots"]:
        for c in s["candidates"]:
            c["icon"] = HOSTILE[at % len(HOSTILE)]
            at += 1
    _edit_twink(scenario, report)
    out = _drive(tmp_path / "node", scenario)
    [view] = _views(out)
    assert view["char-gear"] and view["char-twink"]
    for where in ("char-gear", "char-twink"):
        assert all(b["imgs"] == [] for b in view[where]), where
    assert out["images"] == [] and not out["traps"]


@pytest.mark.parametrize(
    "origins",
    [
        pytest.param({"icon": "http://wow.zamimg.com"}, id="constructed-http"),
        pytest.param({"icon": ICON + "/"}, id="constructed-slash"),
        pytest.param({"icon": ICON + "/images"}, id="constructed-path"),
        pytest.param({"icon": "https://u@wow.zamimg.com"}, id="constructed-user"),
        pytest.param({"portrait": ICON}, id="constructed-other-kind"),
        pytest.param({"Icon": ICON}, id="constructed-other-key"),
        pytest.param([ICON], id="constructed-list"),
        pytest.param(ICON, id="constructed-string"),
        pytest.param({}, id="constructed-empty"),
    ],
)
def test_an_origin_list_that_is_not_https_origins_draws_no_picture_constructed(
    server: Any, both: Path, tables: Path, tmp_path: Path, origins: Any
) -> None:
    scenario = twink_tab._scenario(server, [{"pictures": True}])
    assert _gear(scenario)["item_icons"]
    scenario["commands"] = {**scenario["commands"], "image_origins": origins}
    out = _drive(tmp_path / "node", scenario)
    [view] = _views(out)
    assert view["char-gear"] and all(b["imgs"] == [] for b in view["char-gear"])
    assert out["images"] == []


# ─── the page: crew rows ─────────────────────────────────────────────────────


def _save_profile(data: Path, key: str, url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """A saved Blizzard profile of `key` in the server's user data folder,
    its portrait address `url` (constructed)."""
    monkeypatch.setattr(platformdirs, "user_data_path", lambda *a, **k: data)
    first, second = key.split("-")
    ok = bnet.PartState(status="ok", fetched_at="2026-11-29T12:00:00Z")
    bnet.save_profile(
        bnet.BnetProfile(
            game="forever",
            region="us",
            name=f"{first} {second}",
            first_name=first,
            second_name=second,
            fetched_at="2026-11-29T12:00:00Z",
            character_state=ok,
            equipment_state=bnet.PartState(status="not_asked"),
            portrait=[bnet.BnetAsset(key="avatar", url=url)],
            portrait_state=ok,
            guild_state=bnet.PartState(status="not_asked"),
        ),
        {},
    )


def _crew_drive(crew: Any, folder: Path, origins: Any) -> dict[str, Any]:
    folder.mkdir(parents=True, exist_ok=True)
    scenario = {
        "ids": _page_ids(),
        "sep": os.sep,
        "commands": {
            "commands": _commands(crew.server),
            "home": "",
            "sep": os.sep,
            "image_origins": origins,
        },
        "first_flavor": FLAVOR,
        "trees": {},
        "explains": {},
        "runs": [],
        "held": [],
        "steps": [{"crew_tab": True}, {"pictures": True}],
        "crew_server": f"http://127.0.0.1:{crew.server.port}",
        "crew_token": crew.server.token,
        "outcomes": {
            str(code): ui._outcome(ui._Run(code, [], [], False, False), None) for code in range(4)
        },
    }
    text = crew_tab._harness()
    text = text.replace(crew_tab._VIEW_ANCHOR, "ctx.URL = URL;\n" + _VIEW + crew_tab._VIEW_ANCHOR)
    text = text.replace(crew_tab._ANCHOR, _STEPS.lstrip("\n") + crew_tab._ANCHOR, 1)
    harness = folder / "m22-10-harness.js"
    harness.write_text(text, encoding="utf-8")
    data = folder / "m22-10-scenario.json"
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
    return out


def test_a_crew_row_shows_a_portrait_only_from_a_saved_profile_constructed(
    crew_at: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    crew = crew_at(book({KEY_A: player(), KEY_B: player()}))
    _save_profile(crew.data, KEY_A, AVATAR, monkeypatch)
    out = _crew_drive(crew, tmp_path / "node", dict(pictures.ORIGINS))
    view = next(s["pictures"] for s in out["steps"] if "pictures" in s)
    boxes = view["crew-table"]
    # One box, KEY_A's: KEY_B has no saved profile, so no box at all.
    assert len(boxes) == 1 and boxes[0]["cls"] == "pic pic-portrait"
    assert [i["src"] for i in boxes[0]["imgs"]] == [AVATAR]
    assert out["images"] == [AVATAR]
    rows = next(s for s in out["steps"] if "rows" in s)["rows"]
    assert any(KEY_A in " ".join(r) for r in rows) and any(KEY_B in " ".join(r) for r in rows)


def test_a_crew_portrait_on_another_origin_list_is_not_drawn_constructed(
    crew_at: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    crew = crew_at(book({KEY_A: player()}))
    _save_profile(crew.data, KEY_A, AVATAR, monkeypatch)
    out = _crew_drive(crew, tmp_path / "node", {"icon": ICON})
    view = next(s["pictures"] for s in out["steps"] if "pictures" in s)
    assert [b["imgs"] for b in view["crew-table"]] == [[]] and out["images"] == []
