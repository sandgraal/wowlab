"""The gear on a paperdoll in `wowlab ui` (M25-06).

The Character page lays the gear out as the in-game character sheet does:
the left column, the figure, the right column, the weapons below
(`GEAR_COLUMNS`). Each slot is a square: the item's icon (`char gear
--json`'s `item_icons`, through the picture check) framed in its quality's
colour, the item level in a corner, a tip on hover or focus (name, item
level, enchant, gems), and a click that opens the details and the Wowhead
link. An empty slot is its outline. The centre shows the banner's art. The
squares are buttons in the sheet's order, so the keyboard reaches them in
that order. Below 40rem the style sheet stacks the paperdoll into a list
(the browser check at 320 px is `test_ui_contrast.py`'s reflow test).

The page is driven under Node with the stand-in DOM and the Account,
Character and art harnesses (`test_ui_art_page.py`), fed what the real CLI
printed through the real server for the captured install
(`fixtures/macos/`). Cases labelled `constructed` edit that real report
before the page reads it: icon addresses (Wowhead's icon CDN, nothing
fetched), slots moved to empty, a two-hander's empty off hand, and a stored
banner picture (a hash and kind, no image bytes). Nothing reads or writes a
real install.
"""

# ruff: noqa: F811 - `scene` is an imported fixture, requested by name

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import test_ui_art_page as art_page
import test_ui_character as char_tab
import test_ui_explorer as first_stage
from test_ui_account import both, no_env_flavor  # noqa: F401 - the fixtures
from test_ui_art_page import scene  # noqa: F401 - the fixture
from test_ui_character import NEWER, timed  # noqa: F401 - the fixture

from wowlab_core import gear, pictures, ui

home = first_stage.home
install = first_stage.install
server = first_stage.server

_TEMPLATES = Path(ui.__file__).resolve().parent / "templates"
GEAR = ["char", "gear"]
LEFT, RIGHT, WEAPONS = char_tab.SHEET[:8], char_tab.SHEET[8:16], char_tab.SHEET[16:]

_VIEW = r"""
ctx.URL = URL;  // as test_ui_pictures.py gives it: an icon's address is parsed
// Whether `e` or a box it sits in, up to `top`, is hidden.
function shut(e, top) {
  for (let p = e; p && p !== top; p = p.parentElement) if (p.hidden) return true;
  return false;
}
function dollView() {
  const box = ids["char-gear"];
  const doll = box.all().find((e) => has(e, "doll"));
  if (!doll) return { doll: null };
  const first = (e, c) => e.all().find((x) => has(x, c)) || null;
  const imgs = (e) => e.all().filter((x) => x.tagName === "img").map((img) => String(img.src));
  const slot = (li) => {
    const tile = first(li, "gear-tile");
    const level = first(li, "gear-level");
    const tip = first(li, "gear-tip");
    const detail = first(li, "gear-detail");
    const name = first(li, "gear-name");
    return {
      line: (first(li, "gear-slot") || { textContent: null }).textContent,
      row: li.className,
      tile: { tag: tile.tagName, cls: tile.className, label: tile.getAttribute("aria-label"), role: tile.getAttribute("role"),
        expanded: tile.getAttribute("aria-expanded"), imgs: imgs(tile), pics: tile.all().filter((x) => has(x, "pic")).length },
      level: level ? level.children[level.children.length - 1].textContent : null,
      tip: tip ? tip.children.map((c) => ({ text: c.textContent, cls: c.className })) : null,
      detailHidden: detail ? detail.hidden : null,
      detailFirst: detail && detail.children.length ? detail.children[0].className : null,
      name: name ? { tag: name.tagName, text: name.textContent, cls: name.className } : null,
      tipOff: has(li, "tip-off"),
    };
  };
  return {
    doll: doll.className,
    parts: doll.children.map((c) => c.className),
    columns: doll.children.filter((c) => c.tagName === "ul").map((ul) => ul.children.map(slot)),
    figure: (() => { const f = first(doll, "doll-figure"); return f ? { imgs: imgs(f), children: f.children.length } : null; })(),
    // What Tab reaches inside the gear, in document order: the squares,
    // and any link or button in an open detail.
    tabs: box.all().filter((e) => (e.tagName === "button" || e.tagName === "a" || e.tabIndex === 0) && !shut(e, box))
      .map((e) => e.tagName + "|" + e.className.split(" ")[0] + "|" + (e.getAttribute("aria-label") || e.textContent)),
    focused: documentStub.activeElement && has(documentStub.activeElement, "gear-tile") ? documentStub.activeElement.getAttribute("aria-label") : null,
  };
}
"""

_STEPS = r"""
      } else if (step.doll !== undefined) {
        out.steps.push({ doll: dollView() });
      } else if (step.escape !== undefined) {
        const tiles = ids["char-gear"].all().filter((e) => has(e, "gear-tile") && e.tagName === "button");
        tiles[step.escape].dispatchEvent({ type: "keydown", key: "Escape" }); await tick();
        out.steps.push({ doll: dollView() });
"""


def _harness() -> str:
    text = art_page._harness()
    anchor, view_anchor = art_page.hub_tab._ANCHOR, art_page.hub_tab._VIEW_ANCHOR
    assert text.count(anchor) == 1 and text.count(view_anchor) == 1
    text = text.replace(view_anchor, _VIEW + view_anchor, 1)
    return text.replace(anchor, _STEPS.lstrip("\n") + anchor, 1)


def _drive(folder: Path, scenario: dict[str, Any]) -> dict[str, Any]:
    original = char_tab._harness
    char_tab._harness = _harness
    try:
        out: dict[str, Any] = char_tab._drive(folder, scenario)
    finally:
        char_tab._harness = original
    assert out.get("error") is None, out.get("error")
    assert out["traps"] == []
    return out


def _dolls(out: dict[str, Any]) -> list[dict[str, Any]]:
    return [s["doll"] for s in out["steps"] if "doll" in s]


def _gear(scenario: dict[str, Any]) -> dict[str, Any]:
    report: dict[str, Any] = art_page._report(scenario, GEAR, art_page._one(NEWER))
    return report


def _icon(slot: int) -> str:
    return f"{pictures.ORIGINS['icon']}/images/wow/icons/medium/inv_constructed_{slot}.jpg"


def _with_icons(report: dict[str, Any]) -> None:
    """Constructed: an icon address on Wowhead's icon CDN for each filled slot."""
    report["item_icons"] = [{"slot": s["slot"], "url": _icon(s["slot"])} for s in report["slots"]]
    report["icons_absent"] = None


def _empty(report: dict[str, Any], numbers: set[int]) -> None:
    """Constructed: the filled slots in `numbers` moved to `empty_slots`."""
    moved = [s for s in report["slots"] if s["slot"] in numbers]
    report["slots"] = [s for s in report["slots"] if s["slot"] not in numbers]
    report["empty_slots"] += [{"slot": s["slot"], "slot_name": s["slot_name"]} for s in moved]
    report["item_links"] = [i for i in report.get("item_links", []) if i["slot"] not in numbers]
    report["item_icons"] = [i for i in report.get("item_icons", []) if i["slot"] not in numbers]


def _slots(report: dict[str, Any]) -> dict[int, dict[str, Any]]:
    rows = {s["slot"]: dict(s, filled=True) for s in report["slots"]}
    rows.update({s["slot"]: dict(s, filled=False) for s in report["empty_slots"]})
    return rows


def _line(slot: dict[str, Any]) -> str:
    return char_tab._slot_line(slot)


def _label(slot: dict[str, Any]) -> str:
    """A square's name for a screen reader: the slot, the item and its
    level, for a filled one; the slot and "empty" for an empty one."""
    if not slot.get("filled", True):
        return f"{slot['slot_name']}, empty"
    level = "" if slot["item_level"] is None else f", item level {slot['item_level']}"
    return f"{slot['slot_name']}: {slot['name']}{level}, details"


# The bar under the paperdoll (M25-43): its one button until a model is shown.
SHOW_3D = "button|doll-3d-show|Show in 3D"


def _stop(slot: dict[str, Any]) -> str:
    """What the view lists for a square that Tab reaches."""
    if slot["filled"]:
        return f"button|gear-more|{_label(slot)}"
    return f"span|gear-tile|{_label(slot)}"


# ─── the layout ──────────────────────────────────────────────────────────────


def test_full_gear_stands_round_the_figure_with_icons_levels_and_tips_constructed(
    scene: Any, tmp_path: Path
) -> None:
    """Every slot the capture gives, in the sheet's three columns with the
    figure between the first two; each filled square holds its icon, its
    quality's colour class and its item level in the corner; each tip says
    the slot, the name, the item level, the enchant and the gems."""
    scenario = scene([{"char_tab": True}, {"doll": True}])
    report = _gear(scenario)
    _with_icons(report)
    art_page._set(scenario, GEAR, art_page._one(NEWER), report)
    out = _drive(tmp_path / "node", scenario)
    [view] = _dolls(out)
    assert view["parts"] == [
        "gear-col doll-left",
        "doll-centre",
        "gear-col doll-right",
        "gear-col gear-weapons",
    ]
    rows = _slots(report)
    assert len(rows) == 19
    for column, numbers in zip(view["columns"], (LEFT, RIGHT, WEAPONS), strict=True):
        assert [c["line"] for c in column] == [_line(rows[n]) for n in numbers]
    drawn = [s for column in view["columns"] for s in column]
    for shown, number in zip(drawn, char_tab.SHEET, strict=True):
        slot = rows[number]
        if not slot["filled"]:
            continue
        tile = shown["tile"]
        assert tile["tag"] == "button" and tile["expanded"] == "false"
        assert tile["label"] == _label(slot)
        assert tile["imgs"] == [_icon(number)] and tile["pics"] == 1
        colour = gear.colour_class(slot["colour"])
        assert colour is not None and colour in tile["cls"].split()
        assert shown["level"] == str(slot["item_level"])
        tip = [t["text"] for t in shown["tip"]]
        enchant = "No enchant" if slot["enchant_id"] is None else f"Enchant id {slot['enchant_id']}"
        expected = [_line(slot), slot["name"], f"Item level {slot['item_level']}", enchant]
        if slot["gem_ids"]:
            expected.append("Gem ids " + ", ".join(map(str, slot["gem_ids"])))
        assert tip == expected, number
        assert colour in shown["tip"][1]["cls"].split()
        assert _icon(number) in out["images"]
        # The detail leads with the name (the Wowhead link when there is one).
        assert shown["detailHidden"] is True and shown["detailFirst"].startswith("gear-name")


def test_empty_slots_show_their_outline_constructed(scene: Any, tmp_path: Path) -> None:
    """An empty slot is an outlined square that is not a button, with an
    empty picture box, and its tip names the slot and says Empty. It is a
    keyboard stop with a name ("Head, empty"), so focus shows its tip."""
    scenario = scene([{"char_tab": True}, {"doll": True}])
    report = _gear(scenario)
    _with_icons(report)
    _empty(report, {1, 5, 10})
    art_page._set(scenario, GEAR, art_page._one(NEWER), report)
    [view] = _dolls(_drive(tmp_path / "node", scenario))
    rows = _slots(report)
    drawn = dict(zip(char_tab.SHEET, [s for c in view["columns"] for s in c], strict=True))
    empty = {n for n, s in rows.items() if not s["filled"]}
    assert {1, 5, 10} <= empty
    for number in empty:
        shown = drawn[number]
        assert "gear-row-empty" in shown["row"].split()
        assert shown["tile"]["tag"] == "span"
        assert shown["tile"]["cls"] == "gear-tile gear-tile-empty"
        assert shown["tile"]["imgs"] == [] and shown["tile"]["pics"] == 1
        assert shown["level"] is None and shown["name"] is None
        assert [t["text"] for t in shown["tip"]] == [_line(rows[number]), "Empty"]
        assert shown["tile"]["label"] == _label(rows[number])
        assert shown["tile"]["role"] == "img"
    # Every square, filled or empty, is a stop, in the sheet's order; then,
    # under the paperdoll, Show in 3D (M25-43).
    assert view["tabs"] == [_stop(rows[n]) for n in char_tab.SHEET] + [SHOW_3D]


def test_an_empty_off_hand_stays_an_outline_in_its_place_constructed(
    scene: Any, tmp_path: Path
) -> None:
    """The main hand filled and no off hand (as with a two-hander): the
    weapons row keeps its three places, the main hand filled, the off hand
    its outline, then the ranged slot."""
    # Telling a real two-hander apart (the game shows it dimmed in the off
    # hand) needs an item type that `char gear --json` does not carry yet.
    scenario = scene([{"char_tab": True}, {"doll": True}])
    report = _gear(scenario)
    _with_icons(report)
    by_slot = {s["slot"]: s for s in report["slots"]}
    assert 16 in by_slot, "the capture's main hand"
    _empty(report, {17})
    art_page._set(scenario, GEAR, art_page._one(NEWER), report)
    [view] = _dolls(_drive(tmp_path / "node", scenario))
    weapons = view["columns"][2]
    rows = _slots(report)
    assert [w["line"] for w in weapons] == [_line(rows[n]) for n in WEAPONS]
    main, off, ranged = weapons
    assert main["tile"]["tag"] == "button" and main["tile"]["label"] == _label(rows[16])
    assert by_slot[16]["name"] in main["tile"]["label"]
    assert off["tile"]["cls"] == "gear-tile gear-tile-empty"
    assert [t["text"] for t in off["tip"]] == [_line(rows[17]), "Empty"]
    assert ranged["line"] == _line(rows[18])


# ─── the keyboard ────────────────────────────────────────────────────────────


def test_the_keyboard_reaches_the_squares_in_sheet_order_and_escape_closes(
    scene: Any, tmp_path: Path
) -> None:
    """Tab reaches every square in the sheet's order, left column, right
    column, weapons, empty ones too, then Show in 3D under the paperdoll
    (M25-43), and nothing else until a detail opens; then its
    name link and its copy button follow its square. Opening another detail
    closes the first. Escape closes an open detail and puts focus back on
    its square; with none open it hides the tip (until the pointer or focus
    leaves)."""
    steps = [
        {"char_tab": True},
        {"doll": True},
        {"item": 0},
        {"doll": True},
        {"item": 1},
        {"doll": True},
        {"escape": 1},
        {"escape": 1},
    ]
    scenario = scene(steps)
    report = _gear(scenario)
    out = _drive(tmp_path / "node", scenario)
    closed, first_open, second_open, escaped, tip_off = _dolls(out)
    rows = _slots(report)
    stops = [_stop(rows[n]) for n in char_tab.SHEET] + [SHOW_3D]
    filled = [rows[n] for n in char_tab.SHEET if rows[n]["filled"]]
    assert any(not s["filled"] for s in rows.values()), "the capture has empty slots"
    assert closed["tabs"] == stops
    # The first detail open: its name link and its copy button come right
    # after its square, then the rest as before.
    opened = first_open["tabs"]
    at = stops.index(_stop(filled[0]))
    assert opened[: at + 1] == stops[: at + 1]
    assert opened[at + 1] == f"a|gear-name|{filled[0]['name']}"
    assert opened[at + 2].startswith("button|copy|")
    assert opened[at + 3 :] == stops[at + 1 :]
    in_order = [_label(s) for s in filled]
    expanded = [
        s["tile"]["expanded"]
        for c in second_open["columns"]
        for s in c
        if s["tile"]["tag"] == "button"
    ]
    assert expanded.count("true") == 1 and expanded[1] == "true"
    after = [s for c in escaped["columns"] for s in c if s["tile"]["tag"] == "button"]
    assert all(s["tile"]["expanded"] == "false" and s["detailHidden"] for s in after)
    assert escaped["focused"] == in_order[1]
    assert not any(s["tipOff"] for s in after)
    hidden_tip = [s for c in tip_off["columns"] for s in c if s["tipOff"]]
    assert [s["tile"]["label"] for s in hidden_tip] == [in_order[1]]


# ─── the figure ──────────────────────────────────────────────────────────────


def test_the_figure_shows_the_banners_art_constructed(scene: Any, tmp_path: Path) -> None:
    """The centre holds the picture the banner shows (a pinned hero over a
    stored background), from the art route only."""
    scenario = scene([{"char_tab": True}, {"art": True}, {"doll": True}])
    art_page._stock_both(
        scenario,
        NEWER,
        "alliance",
        {"hero": art_page._ready("hero", "webp"), "background": art_page._ready("background")},
    )
    out = _drive(tmp_path / "node", scenario)
    [banner] = art_page._views(out)
    [view] = _dolls(out)
    hero = art_page._address("hero", "webp")
    assert banner["hero"]["pic"]["src"] == hero
    assert view["figure"] == {"imgs": [hero], "children": 1}


def test_with_art_off_the_figure_is_its_gradient_constructed(scene: Any, tmp_path: Path) -> None:
    scenario = scene([{"char_tab": True}, {"art": True}, {"doll": True}])
    every = art_page._report(scenario, art_page.SHOW, art_page.ALL)
    every["level"] = "off"
    art_page._set(scenario, art_page.SHOW, art_page.ALL, every)
    out = _drive(tmp_path / "node", scenario)
    [view] = _dolls(out)
    assert view["figure"] == {"imgs": [], "children": 0}
    assert out["images"] == []


# ─── the style sheet ─────────────────────────────────────────────────────────


def _block(css: str, opening: str) -> str:
    at = css.index(opening)
    depth, end = 0, at
    for end in range(at, len(css)):
        if css[end] == "{":
            depth += 1
        elif css[end] == "}":
            depth -= 1
            if depth == 0:
                break
    return css[at : end + 1]


def test_the_paperdoll_is_a_list_until_40rem() -> None:
    """Outside any media query the paperdoll is one column of rows (each
    square beside its tip), the figure not shown; the columns round the
    figure, and the floating tip and detail, are only from 40rem."""
    css = (_TEMPLATES / "page.css").read_text(encoding="utf-8")
    wide = _block(css, "@media (min-width: 40rem) {")
    outside = css.replace(wide, "")
    assert ".doll { display: grid; gap: var(--space-2) var(--space-3); }" in outside
    assert "grid-template-columns" not in re.search(r"\.doll \{[^}]*\}", outside).group(0)  # type: ignore[union-attr]
    assert ".doll-figure { display: none; }" in outside
    assert "position: absolute" not in "".join(
        re.findall(r"\.doll \.gear-(?:tip|detail)[^{]*\{[^}]*\}", outside)
    )
    assert 'grid-template-areas: "l f r" "w w w";' in wide
    # From 40rem a tip is clipped, never `display: none`, so a screen reader
    # still reads it; hover or focus on its square shows it.
    hidden = re.search(
        r"\.doll \.gear-row:not\(:hover\) \.gear-tile:not\(:focus-visible\)[^{]*\{([^}]*)\}", wide
    )
    assert hidden is not None and "clip-path: inset(50%)" in hidden.group(1)
    assert "display: none" not in "".join(re.findall(r"[^{}]*\.gear-tip[^{]*\{[^}]*\}", wide))
    # An open square keeps its quality border; a ring marks it open.
    opened = re.search(r'\.gear-more\[aria-expanded="true"\] \{([^}]*)\}', css)
    assert opened is not None and "outline:" in opened.group(1)
    assert "border-color" not in opened.group(1) and "color:" not in opened.group(1)
    # The quality colour frames the square: the border takes the text
    # colour, which the server's colour rule sets through `item-name`.
    assert re.search(r"\.doll \.gear-tile \{[^}]*border: 2px solid;", css)
    assert ".item-name." in ui._colour_rules()


def test_the_figure_is_the_art_box_of_the_banner() -> None:
    """The figure is made once with the banner's boxes and painted with the
    banner's hero, so it adds no picture sink and no address."""
    script = (_TEMPLATES / "page.js").read_text(encoding="utf-8")
    assert 'figure: artBox("art-hero doll-figure")' in script
    paint = script[script.index("function artPaint(") : script.index("function artPage(")]
    assert "artInto(boxes.hero, hero);\n    artInto(boxes.figure, hero);" in paint
    assert script.count("artInto(boxes.figure") == 1
