"""Art in the page of `wowlab ui` (M23-11, ADR-0041 (2), COMPANION.md "Art").

`page.js` reads `art show --all` once for the cards, sets the current
character's side on `<html data-faction>`, shows the class, race and spec
icons on the cards (the spec's left out when it is the class's own file,
M25-01), the hero banner, crest, logo and race, class and spec icons on the
character page, and the background in the art layer (decoded first, then
swapped). It asks `art fill` only for the character whose page is shown, once
a page session, when a slot is still on its gradient and art is not off.

The page is driven under Node with the stand-in DOM of `test_ui_explorer.py`
and the Account and Character tabs' steps (`test_ui_account.py`,
`test_ui_character.py`), fed what the real CLI printed through the real
server for the captured install (`fixtures/macos/`, two characters with a lab
record at fixed times, the later on `NEWER`). That CLI has no key and an
empty art store, so every slot it reports is on its gradient: the offline
and no-key look. Cases labelled `constructed` edit a real report before the
page reads it: a side the capture's records cannot give (they predate the
race field), stored pictures (a hash and kind, no image bytes), an art level,
and hostile hashes, kinds and addresses. Nothing reads or writes a real
install, and the stand-in DOM loads no picture.
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any

import pytest
import test_ui_account as hub_tab
import test_ui_character as char_tab
import test_ui_explorer as first_stage
from test_ui_account import both, no_env_flavor  # noqa: F401 - the fixtures
from test_ui_character import ACCOUNT, NEWER, OLDER, timed  # noqa: F401 - the fixture
from test_ui_explorer import FLAVOR, _page_ids, _send

from wowlab_core import ui

home = first_stage.home
install = first_stage.install
server = first_stage.server

_TEMPLATES = Path(ui.__file__).resolve().parent / "templates"
SHOW = ["art", "show"]
FILL = ["art", "fill"]
ALL = {"all_characters": True, "flavor": FLAVOR}
SUMMARY = {"summary": True}
SLOTS = ["background", "hero", "logo", "crest", "class_icon", "spec_icon", "race_icon"]
SHA = {slot: hashlib.sha256(slot.encode()).hexdigest() for slot in SLOTS}
EXT = {"png": "png", "jpeg": "jpg", "webp": "webp"}


def _one(character: str) -> dict[str, Any]:
    return {"character": character, "account": ACCOUNT, "flavor": FLAVOR}


_VIEW = r"""
function artView() {
  const pic = (box) => {
    const img = box.children.find((c) => c.tagName === "img");
    return img ? { src: img.src === undefined ? null : String(img.src), hidden: img.hidden, alt: img.alt } : null;
  };
  const hero = ids["char-art"];
  const faction = documentStub.documentElement.dataset.faction;
  return {
    faction: faction === undefined ? null : faction,
    ground: artGround.children.map((img) => ({ src: img.src === undefined ? null : String(img.src), on: has(img, "on") })),
    hero: { cls: hero.className, pic: pic(hero), children: hero.children.length },
    // The banner's one framed mark (M25-03), and the level its frame shows.
    mark: { cls: ids["char-mark"].className, pic: pic(ids["char-mark"]),
      level: ids["char-mark-level"].textContent },
    banner: ids["char-banner"].className,
    cards: ids["char-cards"].all().filter((e) => has(e, "char-card")).map((card) => ({
      name: (card.all().find((e) => has(e, "card-name")) || { textContent: null }).textContent,
      tiles: card.all().filter((e) => has(e, "art-icon")).map((b) => pic(b)),
      tilesHidden: card.all().filter((e) => has(e, "art-icon")).map((b) => Boolean(b.hidden)),
      tilesIn: [...new Set(card.all().filter((e) => has(e, "art-icon")).map((b) =>
        b.parentElement.className + " " + b.parentElement.parentElement.className))] })),
    artRuns: requests.filter((r) => r.body && r.body.command[0] === "art").map((r) => r.body),
    pendingTimers: timers.length,
    text: roots().filter((e) => e.id !== "commands").map((e) => e.textContent).join("\n"),
  };
}
"""

_STEPS = r"""
      } else if (step.art !== undefined) {
        // "break": every picture fails to load, as with no network.
        if (step.art === "break") {
          for (const img of everywhere().filter((e) => e.tagName === "img")) img.fire("error");
        }
        out.steps.push({ art: artView() });
"""


def _harness() -> str:
    text = hub_tab._harness()
    assert text.count(hub_tab._ANCHOR) == 1 and text.count(hub_tab._VIEW_ANCHOR) == 1
    text = text.replace(hub_tab._VIEW_ANCHOR, _VIEW + hub_tab._VIEW_ANCHOR, 1)
    return text.replace(hub_tab._ANCHOR, _STEPS.lstrip("\n") + hub_tab._ANCHOR, 1)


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


def _views(out: dict[str, Any]) -> list[dict[str, Any]]:
    return [s["art"] for s in out["steps"] if "art" in s]


def _scenario(server: Any, steps: list[dict[str, Any]]) -> dict[str, Any]:
    """The command list (art included), `char list --summary` and `--brief`,
    the four reads of each character, `art show --all`, and `art show` and
    `art fill` of each character, as the real CLI printed them through the
    real server."""
    runs = [hub_tab._run_of(server, ["char", "list"], SUMMARY)]
    runs.append(hub_tab._run_of(server, ["char", "list"], char_tab.LIST_PARAMS))
    for character in (NEWER, OLDER):
        for command in char_tab.PICK_READS:
            runs.append(hub_tab._run_of(server, list(command), _one(character)))
    runs.append(hub_tab._run_of(server, SHOW, ALL))
    for character in (NEWER, OLDER):
        runs.append(hub_tab._run_of(server, SHOW, _one(character)))
        runs.append(hub_tab._run_of(server, FILL, _one(character)))
    return {
        "ids": _page_ids(),
        "sep": os.sep,
        "commands": _send(server, "GET", "/api/commands").json(),
        "first_flavor": FLAVOR,
        "trees": {},
        "explains": {},
        "runs": runs,
        "held": [],
        "steps": steps,
        "art": True,
    }


def _run(scenario: dict[str, Any], command: list[str], params: dict[str, Any]) -> dict[str, Any]:
    [run] = [r for r in scenario["runs"] if r["command"] == command and r["params"] == params]
    return run


def _report(scenario: dict[str, Any], command: list[str], params: dict[str, Any]) -> Any:
    return json.loads(_run(scenario, command, params)["stdout"])


def _set(scenario: dict[str, Any], command: list[str], params: dict[str, Any], report: Any) -> None:
    _run(scenario, command, params)["stdout"] = json.dumps(report)


def _character(report: dict[str, Any], character: str) -> dict[str, Any]:
    rows = report["characters"] if "characters" in report else [report["character"]]
    [row] = [c for c in rows if c["character"] == character]
    return row


def _ready(slot: str, kind: str = "png") -> dict[str, Any]:
    sha = SHA[slot]
    return {
        "source": "pick",
        "state": "ready",
        "sha256": sha,
        "kind": kind,
        "url": f"/api/art/{sha}.{EXT[kind]}",
    }


def _stock(row: dict[str, Any], faction: str | None, chosen: dict[str, Any] | None = None) -> None:
    """Constructed: the row's side and, for each slot in `chosen`, a stored picture."""
    row["facts"]["faction"] = faction
    for s in row["slots"]:
        if chosen and s["slot"] in chosen:
            s["chosen"] = chosen[s["slot"]]


def _stock_both(
    scenario: dict[str, Any],
    character: str,
    faction: str | None,
    chosen: dict[str, Any] | None = None,
) -> None:
    """`_stock` in `art show --all` and in the character's `art fill`
    report (its `character`, which the page takes after a fill)."""
    every = _report(scenario, SHOW, ALL)
    _stock(_character(every, character), faction, chosen)
    _set(scenario, SHOW, ALL, every)
    _stock_fill(scenario, character, faction, chosen)


def _stock_fill(
    scenario: dict[str, Any],
    character: str,
    faction: str | None,
    chosen: dict[str, Any] | None = None,
) -> None:
    filled = _report(scenario, FILL, _one(character))
    _stock(filled["character"], faction, chosen)
    _set(scenario, FILL, _one(character), filled)


def _address(slot: str, kind: str = "png") -> str:
    return f"/api/art/{SHA[slot]}.{EXT[kind]}"


def _art_runs(out: dict[str, Any]) -> list[dict[str, Any]]:
    return [r["body"] for r in out["requests"] if r["body"] and r["body"]["command"][0] == "art"]


@pytest.fixture
def scene(server: Any, timed: Path) -> Any:  # noqa: F811 - the imported fixture
    def make(steps: list[dict[str, Any]]) -> dict[str, Any]:
        return _scenario(server, steps)

    return make


# ─── the script ──────────────────────────────────────────────────────────────


def test_an_art_picture_is_set_only_through_its_check() -> None:
    script = (_TEMPLATES / "page.js").read_text(encoding="utf-8")
    assert script.count(first_stage.ART_SRC) == 1
    assert script.count("function pointArt(img, address) {\n    img.src = address;\n  }") == 1
    calls = [m.start() for m in re.finditer(r"pointArt\(", script)]
    assert len(calls) == 3  # the helper and its two calls
    # Each call is given what `artAddress` returned, checked for null first.
    assert "if (!address) return;" in script[script.index("function artInto(") : calls[1]]
    assert "const address = artAddress(c);" in script[script.index("function artInto(") : calls[1]]
    ground = script.index("async function artGround(")
    assert 'const address = artAddress(c) || "";' in script[ground : calls[2]]
    assert "if (!address) {" in script[ground : calls[2]]
    # The address is built from the hash and kind alone, both checked.
    check = script[script.index("function artAddress(") : script.index("function pointArt(")]
    assert "/^[0-9a-f]{64}$/.test(sha)" in check
    assert 'const ART_EXT = { png: "png", jpeg: "jpg", webp: "webp" };' in script
    assert "Object.prototype.hasOwnProperty.call(ART_EXT, c.kind)" in check
    assert '"/api/art/" + sha + "." + ART_EXT[c.kind]' in check
    # No timer and no motion query: a fill is never on a clock, and the
    # crossfade's length (instant under reduced motion) is the style sheet's.
    art = script[script.index("// ─── art (M23-11") : script.index("// ─── the dressing-room link")]
    for word in ("setTimeout", "setInterval", "matchMedia", "transitionend", "innerHTML"):
        assert word not in art, word


def test_the_style_sheet_makes_the_swap_instant_under_reduced_motion() -> None:
    css = (_TEMPLATES / "page.css").read_text(encoding="utf-8")
    assert ".art-ground img { opacity: 0; transition: opacity 400ms ease; }" in css
    assert ".art-ground img.on { opacity: 1; }" in css
    reduced = css[css.index("@media (prefers-reduced-motion: reduce) {\n  .art-ground") :]
    assert reduced.startswith(
        "@media (prefers-reduced-motion: reduce) {\n  .art-ground img { transition: none; }"
    )


def test_the_banner_is_in_the_shell_with_a_fixed_shape() -> None:
    """M25-03: one banner, the art box (holding nothing but its picture) and
    one band over its foot with the class stripe, the framed mark, the
    header and Choose art, in that order; no floating tiles. M25-05 put the
    guild line (its armory link) between the header and Choose art."""
    html = (_TEMPLATES / "page.html").read_text(encoding="utf-8")
    banner = (
        '<div id="char-banner" class="char-banner">\n'
        '<div id="char-art" class="art-hero" aria-hidden="true"></div>\n'
        '<div class="char-band">\n'
        '<span class="card-stripe band-stripe" aria-hidden="true"></span>\n'
        '<span id="char-mark" class="art-mark card-level" aria-hidden="true">'
        '<span id="char-mark-level"></span></span>\n'
        '<div id="char-header"></div>\n'
        '<p id="char-guild" class="char-profiles" hidden>'
        '<span class="profiles-title">Guild:</span>\n'
        '<a id="char-guild-link" class="dressing-link" target="_blank" '
        'rel="noopener noreferrer" hidden></a>'
        '<span id="char-guild-text" class="profiles-why"></span>\n'
        "</p>\n"
        '<button id="art-open" class="link-button" type="button" hidden>Choose art</button>\n'
        "</div>\n</div>\n"
    )
    assert html.count(banner) == 1
    assert html.count('id="char-header"') == 1
    css = (_TEMPLATES / "page.css").read_text(encoding="utf-8")
    assert ".art-hero { width: 100%; aspect-ratio: 1920 / 620; }" in css
    script = (_TEMPLATES / "page.js").read_text(encoding="utf-8")
    for gone in ("art-crest", "art-logo", "ART_PAGE"):
        assert gone not in css and gone not in html and gone not in script, gone


def test_a_view_keeps_its_padding_with_or_without_a_side() -> None:
    """The faction changes a view's scrim, never its padding, so the side
    arriving after the first paint moves nothing."""
    css = (_TEMPLATES / "page.css").read_text(encoding="utf-8")
    assert re.search(r"\[data-faction\][^{]*\{[^}]*padding", css) is None
    assert "main > section { display: flex; flex-direction: column; gap: var(--space-4); " in css
    assert "min-width: 0; padding: var(--space-4); }" in css
    assert "  main > section { padding: var(--space-2); }" in css


# ─── the page ────────────────────────────────────────────────────────────────


def test_no_key_and_an_empty_store_show_every_gradient_and_fill_once(
    scene: Any, tmp_path: Path
) -> None:
    """The real CLI's replies: no key, nothing stored. The start reads
    `art show --all` once and fills nothing; opening the character page
    fills that character once, taking its art from the fill's report; going back and forth asks
    nothing more. Every box is drawn, empty, and no word about art shows."""
    steps = [
        {"art": True},
        {"char_tab": True},
        {"art": True},
        {"tab": "account"},
        {"char_tab": True},
    ]
    steps.append({"art": True})
    scenario = scene(steps)
    out = _drive(tmp_path / "node", scenario)
    start, opened, again = _views(out)
    assert start["artRuns"] == [{"command": SHOW, "params": ALL}]
    assert start["faction"] is None
    assert [g["on"] for g in start["ground"]] == [False, False]
    recorded = [c for c in start["cards"] if c["tiles"]]
    assert len(recorded) == 2 and all(c["tiles"] == [None, None, None] for c in recorded)
    # With no picture, nothing is the class's file: every tile is shown.
    assert all(c["tilesHidden"] == [False, False, False] for c in recorded)
    # The page of the latest played: one fill, whose report holds its art.
    assert opened["artRuns"] == [
        {"command": SHOW, "params": ALL},
        {"command": FILL, "params": _one(NEWER)},
    ]
    # The real fill, with no key: the install is asked, and SteamGridDB only
    # answers that it is not available (no request leaves the machine).
    filled = _report(scenario, FILL, _one(NEWER))
    assert any(a["source"] == "install" for a in filled["asked"])
    assert all(a["state"] == "not_available" for a in filled["asked"] if a["source"] != "install")
    assert all(a["state"] != "filled" for a in filled["asked"])
    # The icon tiles sit in the card's foot, never beside its name.
    assert all(c["tilesIn"] == ["card-art card-foot"] for c in recorded)
    # The banner on its gradient, and its one mark showing the level.
    assert opened["hero"]["pic"] is None and opened["hero"]["children"] == 0
    assert opened["mark"]["pic"] is None
    assert opened["mark"]["cls"] == "art-mark card-level mark-icon"
    assert opened["mark"]["level"].isdigit()
    assert again["artRuns"] == opened["artRuns"]
    assert out["images"] == []
    for word in ("SteamGridDB", "wowlab art", "art show", "art fill"):
        assert word not in again["text"], word


def test_offline_every_art_run_fails_and_the_page_keeps_its_gradients(
    scene: Any, tmp_path: Path
) -> None:
    """With every art run failing (no reply), the boxes are drawn, empty,
    the side is cleared, nothing is said, and no fill is asked when nothing
    is known of the character."""
    scenario = scene([{"art": True}, {"char_tab": True}, {"art": True}])
    scenario["runs"] = [r for r in scenario["runs"] if r["command"][0] != "art"]
    out = _drive(tmp_path / "node", scenario)
    start, opened = _views(out)
    assert start["faction"] is None and opened["faction"] is None
    assert [r["command"] for r in opened["artRuns"]] == [SHOW, SHOW]
    assert opened["artRuns"][1]["params"] == _one(NEWER)
    assert opened["hero"]["pic"] is None and opened["mark"]["pic"] is None
    assert all(c["tiles"] in ([], [None, None, None]) for c in opened["cards"])
    assert out["images"] == []
    assert "wowlab art" not in opened["text"]


def test_the_side_follows_the_current_character_constructed(scene: Any, tmp_path: Path) -> None:
    """The latest played sets the side at the start; picking another
    character switches it; a character of no known side clears it."""
    steps = [{"art": True}, {"char_tab": True}, {"art": True}, {"pick": 1}, {"art": True}]
    scenario = scene(steps)
    _stock_both(scenario, OLDER, "horde")
    every = _report(scenario, SHOW, ALL)
    _stock(_character(every, NEWER), "alliance")
    _set(scenario, SHOW, ALL, every)
    # After its fill, NEWER's report says nothing of its side: cleared.
    _stock_fill(scenario, NEWER, None)
    out = _drive(tmp_path / "node", scenario)
    start, opened, picked = _views(out)
    assert start["faction"] == "alliance"
    assert opened["faction"] is None
    picks = [s for s in out["steps"] if "options" in s]
    assert picks and picks[-1]["options"][1]["text"].startswith("Labcharb")
    assert picked["faction"] == "horde"


def test_pictures_show_in_their_boxes_from_the_art_route_constructed(
    scene: Any, tmp_path: Path
) -> None:
    """Stored pictures: the cards' class, race and spec icons, the banner's
    hero and its one mark (the crest, of the crest and class icon both
    stored), and the background, decoded in the hidden layer and then
    swapped on. No fill: no slot is on its gradient."""
    steps = [{"art": True}, {"char_tab": True}, {"art": True}, {"art": "break"}]
    scenario = scene(steps)
    every = _report(scenario, SHOW, ALL)
    chosen = {
        slot: _ready(slot, kind)
        for slot, kind in zip(SLOTS, ["jpeg", "webp", *["png"] * 5], strict=True)
    }
    _stock(_character(every, NEWER), "neutral", chosen)
    _set(scenario, SHOW, ALL, every)
    out = _drive(tmp_path / "node", scenario)
    start, opened, broken = _views(out)
    assert start["faction"] == "neutral"
    bg = _address("background", "jpeg")
    assert start["ground"] == [{"src": bg, "on": True}, {"src": None, "on": False}]
    assert start["pendingTimers"] == 0  # the swap waited on the decode only
    first = start["cards"][0]
    # M25-01: one tile per meaning, class, race, then spec.
    assert first["tiles"] == [
        {"src": _address("class_icon"), "hidden": False, "alt": ""},
        {"src": _address("race_icon"), "hidden": False, "alt": ""},
        {"src": _address("spec_icon"), "hidden": False, "alt": ""},
    ]
    assert first["tilesHidden"] == [False, False, False]
    assert start["cards"][1]["tiles"] == [None, None, None]
    hero = opened["hero"]
    assert hero["pic"] == {"src": _address("hero", "webp"), "hidden": False, "alt": ""}
    assert hero["children"] == 1
    assert opened["mark"]["pic"] == {"src": _address("crest"), "hidden": False, "alt": ""}
    assert opened["mark"]["cls"] == "art-mark card-level mark-crest"
    assert [r["command"] for r in opened["artRuns"]] == [SHOW]
    # A picture that does not load is hidden in its box; nothing moves.
    assert broken["mark"]["cls"] == opened["mark"]["cls"]
    assert broken["hero"]["pic"]["hidden"] is True
    assert broken["mark"]["pic"]["hidden"] is True
    assert set(out["images"]) <= {_address(s, k) for s in SLOTS for k in EXT}
    assert all(r["url"].startswith(("/api/commands", "/api/run")) for r in out["requests"])


def _same_file(slot: str) -> dict[str, Any]:
    """Constructed: the class icon's stored picture, offered for `slot`
    (WoW Forever's one spec per class, whose spec icon is the class icon's
    own file, `art_install.toml`'s first range)."""
    ready = _ready("class_icon")
    return dict(ready, source="install") if slot == "spec_icon" else ready


@pytest.mark.parametrize(
    "same", [True, False], ids=["spec-is-class-constructed", "spec-differs-constructed"]
)
def test_the_spec_tile_is_left_out_when_it_is_the_class_file(
    scene: Any, tmp_path: Path, same: bool
) -> None:
    """M25-01: one icon per meaning. When the spec's picture is the class
    icon's own file (the same stored image, compared by its hash, never by
    a name) the spec tile is left out on the card: one class tile. A spec
    with its own picture keeps its tile. The character page's banner
    (M25-03) draws no spec tile at all: its one mark is the class icon."""
    steps = [{"art": True}, {"char_tab": True}, {"art": True}]
    scenario = scene(steps)
    chosen = {s: _ready(s) for s in ("class_icon", "race_icon", "spec_icon")}
    if same:
        chosen["spec_icon"] = _same_file("spec_icon")
    _stock_both(scenario, NEWER, "neutral", chosen)
    out = _drive(tmp_path / "node", scenario)
    start, opened = _views(out)
    card = start["cards"][0]
    shown = [
        t["src"] for t, hidden in zip(card["tiles"], card["tilesHidden"], strict=True) if not hidden
    ]
    spec = _address("class_icon") if same else _address("spec_icon")
    if same:
        assert shown == [_address("class_icon"), _address("race_icon")]
        assert card["tilesHidden"] == [False, False, True]
    else:
        assert shown == [_address("class_icon"), _address("race_icon"), spec]
    # The character page: one mark, the class icon (no crest stored), and
    # nothing else of the three.
    assert opened["mark"]["pic"]["src"] == _address("class_icon")
    assert opened["hero"]["children"] == 0
    # The other card, with no picture, keeps all three tiles.
    assert start["cards"][1]["tilesHidden"] == [False, False, False]


def test_the_rule_compares_pictures_never_names() -> None:
    script = (_TEMPLATES / "page.js").read_text(encoding="utf-8")
    rule = script[script.index("function artSpecIsClass(") : script.index("function artTiles(")]
    assert 'const spec = artAddress(c.slots.get("spec_icon"));' in rule
    assert 'spec === artAddress(c.slots.get("class_icon")) || spec === artAddress(own)' in rule
    assert 'c.own.get("class_icon")' in rule
    for word in ("name", "spec_id", "class_file", "class_id"):
        assert f".{word}" not in rule, word


def test_a_pinned_class_icon_still_hides_the_games_class_icon_as_spec_constructed(
    scene: Any, tmp_path: Path
) -> None:
    """Domain review of M25-01: on a game whose spec icon is the class
    icon's file, a pinned class icon is shown as the class, and the spec
    slot still resolves to the game folder's class icon. That is the same
    file as the class slot's own picture from the game folder (its install
    candidate), so the spec tile stays left out."""
    scenario = scene([{"art": True}, {"char_tab": True}, {"art": True}])
    game_class = dict(_ready("class_icon"), source="install")
    pinned = dict(_ready("crest"), source="pin")  # another stored picture, pinned
    every = _report(scenario, SHOW, ALL)
    filled = _report(scenario, FILL, _one(NEWER))
    for report in (_character(every, NEWER), filled["character"]):
        _stock(report, "neutral", {"class_icon": pinned, "spec_icon": game_class})
        [cls] = [s for s in report["slots"] if s["slot"] == "class_icon"]
        cls["candidates"] = [pinned, game_class, *cls["candidates"]]
    _set(scenario, SHOW, ALL, every)
    _set(scenario, FILL, _one(NEWER), filled)
    out = _drive(tmp_path / "node", scenario)
    start, opened = _views(out)
    card = start["cards"][0]
    assert card["tiles"][0]["src"] == _address("crest")  # the pin, as the class
    assert card["tilesHidden"] == [False, False, True]
    # The banner's mark is the pinned class icon; the game's never shows.
    assert opened["mark"]["pic"]["src"] == _address("crest")


def test_a_new_background_crossfades_through_the_other_layer_constructed(
    scene: Any, tmp_path: Path
) -> None:
    """Picking OLDER (another background) decodes it in the hidden picture,
    then swaps the two; a picture that cannot be decoded leaves the last."""
    steps = [{"char_tab": True}, {"art": True}, {"pick": 1}, {"art": True}]
    every_slot = {s: _ready(s) for s in SLOTS}

    def stocked() -> dict[str, Any]:
        scenario = scene(steps)
        _stock_both(scenario, NEWER, "alliance", every_slot)
        _stock_both(
            scenario, OLDER, "horde", {**every_slot, "background": _ready("background", "webp")}
        )
        return scenario

    out = _drive(tmp_path / "node", stocked())
    newer, older = _views(out)
    assert newer["ground"] == [
        {"src": _address("background"), "on": True},
        {"src": None, "on": False},
    ]
    assert older["ground"] == [
        {"src": _address("background"), "on": False},
        {"src": _address("background", "webp"), "on": True},
    ]
    # The same, with the second picture failing to decode.
    scenario = stocked()
    scenario["decode_fails"] = [_address("background", "webp")]
    out = _drive(tmp_path / "node2", scenario)
    newer, older = _views(out)
    assert older["ground"][0] == {"src": _address("background"), "on": True}
    assert older["ground"][1]["on"] is False


def test_no_fill_at_level_off_constructed(scene: Any, tmp_path: Path) -> None:
    scenario = scene([{"char_tab": True}, {"pick": 1}, {"art": True}])
    every = _report(scenario, SHOW, ALL)
    every["level"] = "off"
    _set(scenario, SHOW, ALL, every)
    out = _drive(tmp_path / "node", scenario)
    [view] = _views(out)
    assert view["artRuns"] == [{"command": SHOW, "params": ALL}]


def test_no_fill_for_a_character_not_on_screen_constructed(scene: Any, tmp_path: Path) -> None:
    """Both characters are on their gradients, and both cards are on the
    first view: nothing is filled there. Only the character whose page is
    shown is filled, never the other card."""
    steps = [{"art": True}, {"tab": "account"}, {"art": True}, {"char_tab": True}, {"art": True}]
    out = _drive(tmp_path / "node", scene(steps))
    start, home_again, opened = _views(out)
    assert start["artRuns"] == home_again["artRuns"] == [{"command": SHOW, "params": ALL}]
    fills = [r for r in opened["artRuns"] if r["command"] == FILL]
    assert fills == [{"command": FILL, "params": _one(NEWER)}]


def test_a_failed_fill_is_not_asked_again_this_session_constructed(
    scene: Any, tmp_path: Path
) -> None:
    steps = [{"char_tab": True}, {"pick": 1}, {"pick": 0}, {"pick": 1}, {"art": True}]
    scenario = scene(steps)
    for character in (NEWER, OLDER):
        run = _run(scenario, FILL, _one(character))
        run["exit_code"], run["stdout"], run["stderr"] = 1, "", "wowlab: the download failed"
    out = _drive(tmp_path / "node", scenario)
    [view] = _views(out)
    fills = [r["params"]["character"] for r in view["artRuns"] if r["command"] == FILL]
    assert fills == [NEWER, OLDER]


def test_a_picture_appears_after_a_fill_constructed(scene: Any, tmp_path: Path) -> None:
    """The fill's report brings the stored pictures: the hero and the
    card's icons show them, with no `art show` after the fill."""
    scenario = scene([{"char_tab": True}, {"art": True}])
    chosen = {s: _ready(s) for s in ("hero", "class_icon", "spec_icon")}
    _stock_fill(scenario, NEWER, "horde", chosen)
    out = _drive(tmp_path / "node", scenario)
    [view] = _views(out)
    assert view["faction"] == "horde"
    assert [r["command"] for r in view["artRuns"]] == [SHOW, FILL]
    assert view["hero"]["pic"]["src"] == _address("hero")
    newer = next(c for c in view["cards"] if c["tiles"])
    assert [t and t["src"] for t in newer["tiles"]] == [
        _address("class_icon"),
        None,
        _address("spec_icon"),
    ]


HOSTILE: list[dict[str, Any]] = [
    {"sha256": SHA["hero"].upper()},
    {"sha256": SHA["hero"][:63]},
    {"sha256": SHA["hero"] + "0"},
    {"sha256": "../" + SHA["hero"][3:]},
    {"sha256": SHA["hero"][:62] + chr(0x660) + chr(0x661)},  # Arabic-Indic digits
    {"sha256": 12345},
    {"kind": "svg"},
    {"kind": "jpg"},
    {"kind": "png?x=1"},
    {"kind": "__proto__"},
    {"kind": "constructor"},
    {"kind": "toString"},
    {"url": "https://evil.example/api/art/" + SHA["hero"] + ".png"},
    {"url": "/api/art/" + SHA["hero"] + ".png?x"},
    {"url": "//evil.example/x.png"},
    {"state": "off"},
    {"state": "missing"},
]


@pytest.mark.parametrize("change", HOSTILE, ids=[f"{i}_constructed" for i in range(len(HOSTILE))])
def test_hostile_hashes_kinds_and_addresses_are_refused(
    scene: Any, tmp_path: Path, change: dict[str, Any]
) -> None:
    scenario = scene([{"art": True}, {"char_tab": True}, {"art": True}])
    every = _report(scenario, SHOW, ALL)
    bad = {**_ready("hero"), **change}
    chosen = {s: copy.deepcopy(bad) for s in SLOTS}
    _stock(_character(every, NEWER), "alliance", chosen)
    _set(scenario, SHOW, ALL, every)
    out = _drive(tmp_path / "node", scenario)
    start, opened = _views(out)
    assert out["images"] == []
    assert start["ground"] == [{"src": None, "on": False}, {"src": None, "on": False}]
    assert opened["hero"]["pic"] is None and opened["mark"]["pic"] is None
    assert all(t is None for c in start["cards"] for t in c["tiles"])


def test_a_report_of_another_shape_draws_gradients_constructed(scene: Any, tmp_path: Path) -> None:
    scenario = scene([{"art": True}, {"char_tab": True}, {"art": True}])
    _set(
        scenario,
        SHOW,
        ALL,
        {"level": "full", "characters": [None, 3, {"account": 1}, {"slots": "x"}]},
    )
    out = _drive(tmp_path / "node", scenario)
    start, opened = _views(out)
    assert out["images"] == [] and start["faction"] is None and opened["hero"]["pic"] is None


# ─── the banner (M25-03) ─────────────────────────────────────────────────────


def _pin(slot: str, kind: str = "png") -> dict[str, Any]:
    """Constructed: the player's own pin for `slot`, stored and ready."""
    return {**_ready(slot, kind), "source": "pin", "key": "character"}


def test_the_banner_takes_the_background_and_the_class_icon_when_alone_constructed(
    scene: Any, tmp_path: Path
) -> None:
    """With no hero picture, the banner shows the background; with no crest,
    the mark shows the class icon (never the spec or race icon)."""
    scenario = scene([{"char_tab": True}, {"art": True}])
    chosen = {s: _ready(s) for s in ("background", "class_icon", "spec_icon", "race_icon")}
    _stock_both(scenario, NEWER, "horde", chosen)
    out = _drive(tmp_path / "node", scenario)
    [view] = _views(out)
    assert view["hero"]["pic"]["src"] == _address("background")
    assert view["mark"]["pic"]["src"] == _address("class_icon")
    assert view["mark"]["cls"] == "art-mark card-level mark-icon"
    assert _address("spec_icon") not in [view["hero"]["pic"]["src"], view["mark"]["pic"]["src"]]


def test_the_players_pins_lead_the_banner_constructed(scene: Any, tmp_path: Path) -> None:
    """What `art show` chose for each slot leads, a pin when the player made
    one: a pinned hero over a stored background, and a pinned crest over a
    stored class icon. A pinned background shows when the hero has none."""
    scenario = scene([{"char_tab": True}, {"art": True}, {"pick": 1}, {"art": True}])
    _stock_both(
        scenario,
        NEWER,
        "alliance",
        {
            "hero": _pin("hero", "jpeg"),
            "background": _ready("background"),
            "crest": _pin("crest"),
            "class_icon": _ready("class_icon"),
        },
    )
    _stock_both(scenario, OLDER, "horde", {"background": _pin("background", "webp")})
    out = _drive(tmp_path / "node", scenario)
    newer, older = _views(out)
    assert newer["hero"]["pic"]["src"] == _address("hero", "jpeg")
    assert newer["mark"]["pic"]["src"] == _address("crest")
    assert newer["mark"]["cls"] == "art-mark card-level mark-crest"
    assert older["hero"]["pic"]["src"] == _address("background", "webp")
    # OLDER has no crest or icon: the mark's picture goes, its level shows.
    assert older["mark"]["pic"] is None and older["mark"]["level"].isdigit()
    assert older["hero"]["children"] == 1


def test_art_off_leaves_the_banner_on_its_gradient_in_the_class_colour_constructed(
    scene: Any, tmp_path: Path
) -> None:
    """At level off every slot is a gradient: no picture in the banner, the
    level in the mark's frame, the banner in the character's class look."""
    scenario = scene([{"char_tab": True}, {"art": True}])
    every = _report(scenario, SHOW, ALL)
    every["level"] = "off"
    _set(scenario, SHOW, ALL, every)
    gear = _report(scenario, ["char", "gear"], _one(NEWER))
    out = _drive(tmp_path / "node", scenario)
    [view] = _views(out)
    assert view["hero"]["pic"] is None and view["hero"]["children"] == 0
    assert view["mark"]["pic"] is None
    assert view["mark"]["level"] == str(gear["level"])
    token = gear["identity"].get("class_file")
    look = ["char-banner", f"cls-{token.lower()}"] if token else ["char-banner"]
    assert view["banner"].split() == look
    assert out["images"] == []


def test_a_logo_alone_on_its_gradient_asks_no_fill_and_the_picker_offers_no_logo_constructed(
    scene: Any, tmp_path: Path
) -> None:
    """The page shows no logo (M25-03): every other slot stored, the logo on
    its gradient, and opening the page asks no `art fill`; the picker's
    slot select offers no Logo."""
    scenario = scene([{"char_tab": True}, {"art": True}])
    _stock_both(scenario, NEWER, "horde", {s: _ready(s) for s in SLOTS if s != "logo"})
    out = _drive(tmp_path / "node", scenario)
    [view] = _views(out)
    assert [r["command"] for r in view["artRuns"]] == [SHOW]
    assert view["hero"]["pic"]["src"] == _address("hero")
    html = (_TEMPLATES / "page.html").read_text(encoding="utf-8")
    select = html[html.index('<select id="art-slot">') :]
    select = select[: select.index("</select>")]
    assert 'value="logo"' not in select and "Logo" not in select
    assert 'value="crest"' in select and 'value="hero"' in select


# ─── several game folders ────────────────────────────────────────────────────


def test_every_game_folder_with_a_card_is_read_once_constructed(
    server: Any,
    both: Path,  # noqa: F811 - the imported fixture
    tmp_path: Path,
) -> None:
    """Two flavor folders (the captures side by side, `test_ui_account.py`):
    one `art show --all` for each, at the start, so a card of either shows
    its icons."""
    scenario = hub_tab._scenario(server, [{"art": True}])
    scenario["art"] = True
    reads = {f: {"all_characters": True, "flavor": f} for f in (hub_tab.BETA, hub_tab.FOREVER)}
    for flavor, params in reads.items():
        run = hub_tab._run_of(server, SHOW, params)
        report = json.loads(run["stdout"])
        who = hub_tab.FIRST if flavor == hub_tab.BETA else hub_tab.WARLOCK
        _stock(_character(report, who), None, {"class_icon": _ready("class_icon")})
        run["stdout"] = json.dumps(report)
        scenario["runs"].append(run)
    out = _drive(tmp_path / "node", scenario)
    [view] = _views(out)
    assert sorted(r["params"]["flavor"] for r in view["artRuns"]) == sorted(reads)
    assert all(r["command"] == SHOW for r in view["artRuns"])
    shown = [c["name"] for c in view["cards"] if c["tiles"] and c["tiles"][0]]
    assert len(shown) == 2, view["cards"]
