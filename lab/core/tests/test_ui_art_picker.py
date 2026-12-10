"""Choose art (M23-12, ADR-0041 (2, 5), COMPANION.md "Art").

The character page's "Choose art" runs `art choices` on its click and
never before. When SteamGridDB lists a picture the store does not hold and
the art level is full, it runs `art fill` once a page session for that
character, then reads the choices again. Each stored image is a tile: its
picture through the one art sink (`artInto`, so `/api/art/<sha>.<ext>`
only) and its author as text. The chosen image's SteamGridDB page goes
into the static link `#art-source`, built from a checked kind and numeric
id on the origin `link_sites.toml` ships. Pins, unpins and the art level
change only through `art pin`, `art unpin` and `art level`, and the art is
read again after each.

Driven under Node with the stand-in DOM of `test_ui_explorer.py` and the
art steps of `test_ui_art_page.py`, fed what the real CLI printed through
the real server for the captured install (`fixtures/macos/`). The images in
the art store are `constructed` (a PNG's leading bytes and filler, put
through the real store; no SteamGridDB image and no game asset), and so are
the authors, ids and kinds of the hostile cases. Nothing reads or writes a
real install.
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any, get_args

import pytest
import test_ui_account as hub_tab
import test_ui_art_page as art_page
import test_ui_character as char_tab
import test_ui_explorer as first_stage
from test_ui_account import no_env_flavor  # noqa: F401 - the fixture
from test_ui_character import NEWER

from wowlab_core import artstore, ui
from wowlab_core.artstore import ArtStore

home = first_stage.home
install = first_stage.install
server = first_stage.server
timed = char_tab.timed

_TEMPLATES = Path(ui.__file__).resolve().parent / "templates"
CHOICES = ["art", "choices"]
FILL = ["art", "fill"]
SHOW = ["art", "show"]
# M23-17: the browse Choose art runs on its click, for the Slot select's
# slot (the shell's first, the background), page 0.
BROWSE0 = {"choices": True, "slot": "background", "page": 0}
ALL = art_page.ALL
_one = art_page._one
SGDB = "https://www.steamgriddb.com"

# Constructed authors: markup, a right-to-left override, a bell, an escape
# sequence, a line separator and a zero-width joiner. Each must show as
# text, with every control or format character as a visible code.
HOSTILE_AUTHORS = [
    '<img src=x onerror="alert(1)">',
    "Evil\u202egnp.exe",
    "bell\x07\x1b[31mred",
    "two\u2028lines\u200d",
]


def _visible(text: str) -> str:
    """What page.js's `visible()` makes of `text`."""
    out = []
    for ch in text:
        cat = unicodedata.category(ch)
        if cat in ("Cc", "Cf", "Zl", "Zp"):
            out.append(f"\u27e8U+{ord(ch):04X}\u27e9")
        else:
            out.append(ch)
    return "".join(out)


@dataclass(frozen=True)
class _Sniff:
    kind: artstore.ImageKind = "png"
    width: int = 64
    height: int = 64


def _png(tag: str) -> bytes:
    """A constructed PNG: the kind's leading bytes, then filler."""
    body = b"\x89PNG\r\n\x1a\n" + tag.encode()
    return body + b"\0" * (96 - len(body))


def _stock(home: Path) -> list[str]:
    """Constructed images in the real store: one per hostile author, as
    SteamGridDB pictures (`hero-<n>`), and one from the game folder with no
    author. Returns their hashes in that order."""
    store = ArtStore()
    assert home in store.root.parents
    shas = []
    for n, author in enumerate(HOSTILE_AUTHORS, start=1):
        put = store.put(
            _png(f"a{n}"), _Sniff(), source="steamgriddb", author=author, asset_id=f"hero-{n}"
        )
        shas.append(put.entry.sha256)
    shas.append(store.put(_png("install"), _Sniff(), source="install").entry.sha256)
    return shas


_VIEW = r"""
// The URL parser the page's link check uses, as test_ui_char_links.py gives it.
ctx.URL = URL;
function pickerView() {
  const src = ids["art-source"];
  return {
    openHidden: ids["art-open"].hidden,
    pickHidden: ids["art-pick"].hidden,
    sideHidden: [ids["art-pin-side"].hidden, ids["art-unpin-side"].hidden],
    level: ids["art-level"].value,
    tiles: ids["art-grid"].children.map((t) => ({
      tag: t.tagName, cls: t.className, on: has(t, "on"),
      kids: t.all().map((e) => e.tagName),
      src: (t.all().find((e) => e.tagName === "img") || {}).src || null,
      text: t.textContent })),
    more: ids["art-more"].hidden ? null : ids["art-more"].textContent,
    link: src.hidden ? null : String(src.href),
    note: ids["art-note"].textContent,
  };
}
"""

_STEPS = r"""
      } else if (step.picker !== undefined) {
        const before = requests.length;
        const s = step.picker;
        if (s.slot !== undefined) { ids["art-slot"].value = s.slot; ids["art-slot"].fire("change"); }
        if (s.open) ids["art-open"].fire("click");
        if (s.tile !== undefined) ids["art-grid"].children[s.tile].fire("click");
        if (s.press) ids["art-" + s.press].fire("click");
        if (s.level !== undefined) { ids["art-level"].value = s.level; ids["art-level"].fire("change"); }
        await tick();
        out.steps.push({ picker: pickerView(), newRequests: requests.slice(before) });
"""


def _harness() -> str:
    text = art_page._harness()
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


def _pickers(out: dict[str, Any]) -> list[dict[str, Any]]:
    return [s for s in out["steps"] if "picker" in s]


def _art_bodies(requests: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [r["body"] for r in requests if r["body"] and r["body"]["command"][0] == "art"]


def _add(scenario: dict[str, Any], server: Any, command: list[str], params: dict[str, Any]) -> Any:
    """The real CLI's reply through the real server, held by the scenario."""
    run = hub_tab._run_of(server, command, params)
    scenario["runs"].append(run)
    return run


def _scene(server: Any, steps: list[dict[str, Any]]) -> dict[str, Any]:
    scenario = art_page._scenario(server, steps)
    _add(scenario, server, CHOICES, _one(NEWER))
    browse = _add(scenario, server, FILL, BROWSE0)
    # The real CLI with no key kept: it lists nothing and asks nothing.
    assert browse["exit_code"] == 0, browse["stderr"]
    assert json.loads(browse["stdout"])["requests"] == 0
    return scenario


def _set(scenario: dict[str, Any], command: list[str], params: dict[str, Any], report: Any) -> None:
    art_page._set(scenario, command, params, report)


def _report(scenario: dict[str, Any], command: list[str], params: dict[str, Any]) -> Any:
    return art_page._report(scenario, command, params)


def _side(scenario: dict[str, Any], faction: str | None, level: str = "full") -> None:
    """Constructed: NEWER's side and the art level in `art show --all`, in
    its own `art show` and in its `art fill` (whose report the page takes
    when the character page opens)."""
    for command, params in ((SHOW, ALL), (SHOW, _one(NEWER)), (FILL, _one(NEWER))):
        report = _report(scenario, command, params)
        report["level"] = level
        art_page._character(report, NEWER)["facts"]["faction"] = faction
        _set(scenario, command, params, report)


OPEN = [{"char_tab": True}, {"picker": {}}, {"picker": {"open": True}}]


# ─── the script and the shell ────────────────────────────────────────────────


def _section() -> str:
    script = (_TEMPLATES / "page.js").read_text(encoding="utf-8")
    return script[
        script.index("// ─── choose art (M23-12") : script.index("// ─── the dressing-room link")
    ]


def test_the_picker_adds_no_sink_and_never_runs_clear_or_key() -> None:
    script = (_TEMPLATES / "page.js").read_text(encoding="utf-8")
    section = _section()
    # Pictures only through `artInto` (the art sink's count is unchanged);
    # links only through `pointOutside` on the static #art-source.
    assert "pointArt(" not in section and ".src" not in section and ".href" not in section
    assert section.count("artInto(box, c);") == 1 and section.count("artAddress(c)") == 1
    assert 'pointOutside(byId("art-source"), url, "steamgriddb");' in section
    assert "/^(hero|grid|logo|icon)-([1-9]\\d{0,9})$/" in section
    assert 'linkOrigins.get("steamgriddb") + "/" + m[1] + "/" + m[2]' in section
    for word in ("innerHTML", "setTimeout", "setInterval", "matchMedia", "fetch(", "createElement"):
        assert word not in section, word
    # The art commands the page names: never `clear` or `key`.
    # Each is a literal list, so test_ui_explorer.py's allowlist sees it.
    named = set(re.findall(r'\["art", "([a-z]+)"\]', script))
    assert "runJson(command, params, false, true)" in section
    # Every call names its command as a literal; only the definition does not.
    assert re.findall(r'artChange\((?!\["art", ")\w*', section) == ["artChange(command"]
    # M25-08: the Crew tab's lists read `art icons` (graded in
    # test_ui_crew_sides.py); it only reads, and fills wowlab's art store.
    assert named == {"show", "fill", "choices", "pin", "unpin", "level", "icons"}, named
    assert '"clear"' not in section and '"key"' not in section and "pins:" not in section


def test_the_shell_holds_the_picker_with_a_static_link() -> None:
    html = (_TEMPLATES / "page.html").read_text(encoding="utf-8")
    assert (
        '<button id="art-open" class="link-button" type="button" hidden>Choose art</button>' in html
    )
    assert '<div id="art-pick" class="art-pick" hidden>' in html
    assert '<button id="art-more" type="button" hidden>More</button>' in html  # M23-17
    assert (
        '<a id="art-source" class="dressing-link" target="_blank" rel="noopener noreferrer" '
        "hidden>See it on SteamGridDB</a>"
    ) in html
    levels = re.findall(r'<option value="([a-z_]+)">', html[html.index('id="art-level"') :])
    assert levels[:3] == ["full", "install", "off"]
    slots = re.findall(r'<option value="([a-z_]+)">', html[html.index('id="art-slot"') :])
    # Every slot a pin can name, in the store's order, but the logo, which
    # the page shows nowhere since M25-03 (the CLI still pins one).
    assert slots[:5] == [s for s in get_args(artstore.Slot) if s != "logo"]


def test_the_site_is_shipped_and_sent_to_the_page(server: Any) -> None:
    listed = first_stage._send(server, "GET", "/api/commands").json()
    assert listed["link_origins"]["steamgriddb"] == SGDB


def test_the_picker_has_no_motion_so_reduced_motion_changes_nothing() -> None:
    css = (_TEMPLATES / "page.css").read_text(encoding="utf-8")
    rules = re.findall(r"(\.art-(?:pick|grid|tile|thumb)[^{]*)\{([^}]*)\}", css)
    assert len(rules) >= 5
    for selector, body in rules:
        for word in ("transition", "animation", "color:"):
            assert word not in body, (selector, word)
    # The only motion of the art stays the background's crossfade, which
    # the reduced-motion block turns off.
    assert css.count("transition: opacity 400ms ease") == 1


def test_the_csp_is_byte_identical_but_for_the_hashes(server: Any) -> None:
    csp = first_stage._page(server).headers["Content-Security-Policy"]
    masked = re.sub(r"'sha256-[A-Za-z0-9+/=]+'", "'sha256-*'", csp)
    # M25-16 (ADR-0034): `script-src` also names the import map and the six
    # vendored three.js files (test_ui_viewer.py); M25-43 adds `blob:` to
    # `connect-src` and `img-src` (ADR-0034's amendment of 2026-12-07).
    assert masked == (
        "default-src 'none'; script-src 'sha256-*' 'sha256-*' 'sha256-*' 'sha256-*' 'sha256-*' 'sha256-*' 'sha256-*' 'sha256-*' 'sha256-*'; style-src 'sha256-*' "
        "'sha256-*'; font-src data:; connect-src 'self' blob:; img-src 'self' "
        "https://wow.zamimg.com https://render.worldofwarcraft.com blob:; frame-ancestors 'none'; "
        "base-uri 'none'; form-action 'none'"
    )
    assert "steamgriddb" not in csp


# ─── the click ───────────────────────────────────────────────────────────────


def test_nothing_is_asked_before_the_click(server: Any, timed: Path, tmp_path: Path) -> None:
    """The page and the button are shown, no `art choices` and no fill for
    the picker run, and no thumbnail is loaded until "Choose art" is
    clicked; the real reply (an empty store, no lists) then draws no tile."""
    out = _drive(tmp_path / "node", _scene(server, OPEN))
    before, opened = _pickers(out)
    assert before["picker"]["openHidden"] is False and before["picker"]["pickHidden"] is True
    assert out["images"] == []
    shown = _art_bodies(out["requests"][: len(out["requests"]) - len(opened["newRequests"])])
    assert all(b["command"] not in (CHOICES,) for b in shown)
    assert [b["command"] for b in shown].count(FILL) <= 1  # the page's own fill (M23-11)
    assert _art_bodies(opened["newRequests"]) == [
        {"command": FILL, "params": BROWSE0},
        {"command": CHOICES, "params": _one(NEWER)},
    ]
    assert opened["picker"]["pickHidden"] is False and opened["picker"]["tiles"] == []
    assert opened["picker"]["link"] is None


def test_without_the_art_commands_the_button_stays_hidden(
    server: Any,
    timed: Path,
    tmp_path: Path,
) -> None:
    scenario = _scene(server, OPEN)
    scenario["art"] = False
    out = _drive(tmp_path / "node", scenario)
    before, opened = _pickers(out)
    assert before["picker"]["openHidden"] is True
    assert _art_bodies(opened["newRequests"]) == []


def test_tiles_show_each_author_as_text_constructed(
    server: Any,
    home: Path,
    timed: Path,
    tmp_path: Path,
) -> None:
    shas = _stock(home)
    steps = [*OPEN, {"picker": {"tile": 1}}, {"picker": {"tile": 4}}]
    out = _drive(tmp_path / "node", _scene(server, steps))
    _, opened, chosen, install_one = _pickers(out)
    tiles = opened["picker"]["tiles"]
    assert len(tiles) == 5
    for tile, sha in zip(tiles, shas, strict=True):
        assert tile["tag"] == "button" and tile["cls"] == "art-tile"
        assert tile["kids"] == ["span", "img", "span"]  # the box, its picture, the author
        assert tile["src"] == f"/api/art/{sha}.png"
    texts = [t["text"] for t in tiles]
    assert texts == [*("By " + _visible(a) for a in HOSTILE_AUTHORS), "Your game folder"]
    assert "\u27e8U+202E\u27e9" in texts[1] and "\u202e" not in "".join(texts)
    assert set(out["images"]) == {f"/api/art/{s}.png" for s in shas}
    # The chosen tile is marked, and its page linked from its kind and id.
    assert [t["on"] for t in chosen["picker"]["tiles"]] == [False, True, False, False, False]
    assert chosen["picker"]["link"] == f"{SGDB}/hero/2"
    assert chosen["newRequests"] == []
    # An image from the game folder has no SteamGridDB page.
    assert install_one["picker"]["link"] is None


HOSTILE_IDS: list[Any] = [
    "hero-0",
    "hero-012",
    "hero-2147483648",
    "hero-99999999999",
    "svg-1",
    "Hero-1",
    "hero-1/../../x",
    "hero-1?x=1",
    "hero-1#x",
    "hero-1\n",
    "hero--1",
    "hero-\u0661",  # an Arabic-Indic digit
    "https://evil.example/hero/1",
    "__proto__",
    12,
    None,
    {"toString": "hero-1"},
]


@pytest.mark.parametrize(
    "asset_id", HOSTILE_IDS, ids=[f"{i}_constructed" for i in range(len(HOSTILE_IDS))]
)
def test_hostile_ids_and_kinds_get_no_link(
    server: Any,
    home: Path,
    timed: Path,
    tmp_path: Path,
    asset_id: Any,
) -> None:
    _stock(home)
    scenario = _scene(server, [*OPEN, {"picker": {"tile": 0}}])
    report = _report(scenario, CHOICES, _one(NEWER))
    report["images"][0]["entry"]["asset_id"] = asset_id
    _set(scenario, CHOICES, _one(NEWER), report)
    out = _drive(tmp_path / "node", scenario)
    chosen = _pickers(out)[-1]["picker"]
    assert chosen["tiles"][0]["on"] is True
    assert chosen["link"] is None


def test_the_largest_id_is_linked_and_the_origin_is_the_shipped_one_constructed(
    server: Any,
    home: Path,
    timed: Path,
    tmp_path: Path,
) -> None:
    _stock(home)
    scenario = _scene(server, [*OPEN, {"picker": {"tile": 0}}])
    report = _report(scenario, CHOICES, _one(NEWER))
    report["images"][0]["entry"]["asset_id"] = "icon-2147483647"
    _set(scenario, CHOICES, _one(NEWER), report)
    out = _drive(tmp_path / "node", scenario)
    assert _pickers(out)[-1]["picker"]["link"] == f"{SGDB}/icon/2147483647"
    # Without the site in the command list's origins, no link at all.
    scenario = copy.deepcopy(scenario)
    del scenario["commands"]["link_origins"]["steamgriddb"]
    out = _drive(tmp_path / "node2", scenario)
    assert _pickers(out)[-1]["picker"]["link"] is None


HOSTILE_ENTRIES: list[dict[str, Any]] = [
    {"sha256": "0" * 63},
    {"sha256": "../" + "0" * 61},
    {"kind": "svg"},
    {"kind": "__proto__"},
    {"url": "https://evil.example/x.png"},
    {"author": {"x": 1}},
]


@pytest.mark.parametrize(
    "change", HOSTILE_ENTRIES, ids=[f"{i}_constructed" for i in range(len(HOSTILE_ENTRIES))]
)
def test_a_hostile_entry_draws_no_picture(
    server: Any,
    home: Path,
    timed: Path,
    tmp_path: Path,
    change: dict[str, Any],
) -> None:
    _stock(home)
    scenario = _scene(server, OPEN)
    report = _report(scenario, CHOICES, _one(NEWER))
    for image in report["images"]:
        if "url" in change:
            image["url"] = change["url"]
        else:
            image["entry"].update(change)
    _set(scenario, CHOICES, _one(NEWER), report)
    out = _drive(tmp_path / "node", scenario)
    tiles = _pickers(out)[-1]["picker"]["tiles"]
    if "author" in change:
        # Not a name: a SteamGridDB picture is said to be SteamGridDB's.
        assert [t["text"] for t in tiles] == ["From SteamGridDB"] * 4 + ["Your game folder"]
    else:
        assert tiles == [] and out["images"] == []


# Where a picture came from decides its label, never the author's absence.
SOURCES: list[tuple[Any, Any, str]] = [
    ("steamgriddb", None, "From SteamGridDB"),
    ("steamgriddb", "Someone", "By Someone"),
    ("install", None, "Your game folder"),
    ("install", "Someone", "Your game folder"),
    ("elsewhere", "Someone", ""),
    (None, "Someone", ""),
    ({"x": 1}, None, ""),
]


@pytest.mark.parametrize(
    ("source", "author", "label"), SOURCES, ids=[f"{i}_constructed" for i in range(len(SOURCES))]
)
def test_the_label_follows_the_source_constructed(
    server: Any,
    home: Path,
    timed: Path,
    tmp_path: Path,
    source: Any,
    author: Any,
    label: str,
) -> None:
    _stock(home)
    scenario = _scene(server, OPEN)
    report = _report(scenario, CHOICES, _one(NEWER))
    report["images"] = report["images"][:1]
    report["images"][0]["entry"].update({"source": source, "author": author})
    _set(scenario, CHOICES, _one(NEWER), report)
    out = _drive(tmp_path / "node", scenario)
    [tile] = _pickers(out)[-1]["picker"]["tiles"]
    assert tile["text"] == label


def test_the_level_shows_full_when_the_art_is_not_known_constructed(
    server: Any,
    timed: Path,
    tmp_path: Path,
) -> None:
    """Every `art show` fails: the character's level is not known, and the
    picker shows the store's default, full."""
    scenario = _scene(server, OPEN)
    scenario["runs"] = [r for r in scenario["runs"] if r["command"] not in (SHOW, FILL)]
    out = _drive(tmp_path / "node", scenario)
    opened = _pickers(out)[-1]["picker"]
    assert opened["pickHidden"] is False and opened["level"] == "full"


# ─── the fill for the picker ─────────────────────────────────────────────────


def _listed(scenario: dict[str, Any], game: list[dict[str, Any]]) -> None:
    """Constructed: SteamGridDB's cached lists name `game` (kept for the
    M23-12 review probe, which holds a fill while the picker is clicked)."""
    report = _report(scenario, CHOICES, _one(NEWER))
    report["game"] = game
    report["game_absent"] = None
    _set(scenario, CHOICES, _one(NEWER), report)


def _browsed(
    scenario: dict[str, Any], page: int, states: list[str], *, more: bool, requests: int = 20
) -> dict[str, Any]:
    """Constructed: what `art fill --choices` printed for the background's
    page ``page``: one hero per state (made-up ids, no picture), ``more``
    and the requests it made. Returns the params the page sends for it."""
    params = {"choices": True, "slot": "background", "page": page}
    items = [
        {
            "asset_type": "hero",
            "asset_id": 100 + n,
            "store_id": f"hero-{100 + n}",
            "author": None,
            "state": state,
            "sha256": None,
            "url": None,
            "thumb": False,
            "slots": ["background", "hero"],
            "fits": [],
            "detail": None,
        }
        for n, state in enumerate(states)
    ]
    report = {
        "level": "full",
        "slot": "background",
        "page": page,
        "page_size": 20,
        "items": items,
        "more": more,
        "requests": requests,
        "limit": 20,
        "problem": None,
    }
    if params == BROWSE0:
        _set(scenario, FILL, BROWSE0, report)
    else:
        scenario["runs"].append(
            {
                "command": FILL,
                "params": params,
                "stdout": json.dumps(report),
                "exit_code": 0,
                "stderr": "",
            }
        )
    return params


def _browses(requests: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [b["params"] for b in _art_bodies(requests) if b["params"].get("choices")]


def test_each_click_runs_one_browse_and_more_is_its_own_click_constructed(
    server: Any,
    timed: Path,
    tmp_path: Path,
) -> None:
    """Choose art runs `art fill --choices` once, for page 0; "More" runs
    it once more, for page 1, only when pressed; at the list's end it is
    gone. No click runs two, and nothing runs between the clicks."""
    steps = [*OPEN, {"picker": {}}, {"picker": {"press": "more"}}, {"picker": {}}]
    scenario = _scene(server, steps)
    _browsed(scenario, 0, ["fetched"] * 20, more=True)
    page1 = _browsed(scenario, 1, ["fetched"] * 5, more=False, requests=5)
    out = _drive(tmp_path / "node", scenario)
    opened, idle, more, after = _pickers(out)[1:]
    assert _browses(opened["newRequests"]) == [BROWSE0]
    assert opened["picker"]["more"] == "More"
    assert idle["newRequests"] == []
    assert _art_bodies(more["newRequests"]) == [
        {"command": FILL, "params": page1},
        {"command": CHOICES, "params": _one(NEWER)},
    ]
    assert more["picker"]["more"] is None
    assert after["newRequests"] == []


def test_pictures_the_cap_left_wait_for_the_next_click_constructed(
    server: Any,
    timed: Path,
    tmp_path: Path,
) -> None:
    """A cold slot's first click spends two of its 20 requests on the
    lists, so two pictures are left: the button and the note say so, and
    its click asks for the same page again."""
    steps = [*OPEN, {"picker": {"press": "more"}}]
    scenario = _scene(server, steps)
    _browsed(scenario, 0, ["fetched"] * 18 + ["not_fetched"] * 2, more=True)
    out = _drive(tmp_path / "node", scenario)
    opened, again = _pickers(out)[1:]
    assert opened["picker"]["more"] == "Get the other 2"
    assert opened["picker"]["note"] == (
        "2 more pictures wait for the next click: press Get the other 2."
    )
    assert _browses(again["newRequests"]) == [BROWSE0]


@pytest.mark.parametrize("level", ["install", "off"])
def test_no_browse_below_level_full_constructed(
    server: Any,
    timed: Path,
    tmp_path: Path,
    level: str,
) -> None:
    scenario = _scene(server, [*OPEN, {"picker": {"press": "more"}}])
    _side(scenario, "horde", level)
    out = _drive(tmp_path / "node", scenario)
    opened, pressed = _pickers(out)[1:]
    assert opened["picker"]["level"] == level and opened["picker"]["more"] is None
    assert [b["command"] for b in _art_bodies(opened["newRequests"])] == [CHOICES]
    assert _browses(pressed["newRequests"]) == []


def test_with_no_key_the_click_asks_nothing_and_offers_no_more(
    server: Any,
    timed: Path,
    tmp_path: Path,
) -> None:
    """The real CLI with no key kept (`_scene`): the browse asks nothing,
    and no button offers another."""
    out = _drive(tmp_path / "node", _scene(server, OPEN))
    opened = _pickers(out)[-1]["picker"]
    assert opened["more"] is None
    assert opened["note"].startswith("no SteamGridDB key is kept")


def test_the_grid_follows_the_slot_select_with_no_request_constructed(
    server: Any,
    home: Path,
    timed: Path,
    tmp_path: Path,
) -> None:
    """The four heroes are offered for the background and the banner, the
    logo for the crest (the Logo slot left the picker in M25-03: the page
    shows no logo), the game folder's picture for every slot; changing the
    slot redraws the grid and asks nothing."""
    _stock(home)
    ArtStore().put(_png("logo"), _Sniff(), source="steamgriddb", author="L", asset_id="logo-9")
    steps = [*OPEN, {"picker": {"slot": "crest"}}, {"picker": {"slot": "hero"}}]
    out = _drive(tmp_path / "node", _scene(server, steps))
    opened, logo, hero = _pickers(out)[1:]
    by = [t["text"] for t in opened["picker"]["tiles"]]
    assert len(by) == 5 and "By L" not in by
    assert [t["text"] for t in logo["picker"]["tiles"]] == ["Your game folder", "By L"]
    assert len(hero["picker"]["tiles"]) == 5
    assert logo["newRequests"] == [] and hero["newRequests"] == []
    # A slot not yet browsed offers its own first click.
    assert logo["picker"]["more"] == "Show SteamGridDB's pictures"


# ─── pins and the level, only through the CLI ────────────────────────────────


def _refreshed(requests: list[dict[str, Any]]) -> list[list[str]]:
    return [b["command"] for b in _art_bodies(requests)][1:]


def test_pins_go_only_through_the_cli(server: Any, home: Path, timed: Path, tmp_path: Path) -> None:
    shas = _stock(home)
    steps = [
        *OPEN,
        {"picker": {"tile": 0, "slot": "hero", "press": "pin-me"}},
        {"picker": {"slot": "background", "press": "pin-side"}},
        {"picker": {"slot": "hero", "press": "unpin-me"}},
        {"picker": {"slot": "background", "press": "unpin-side"}},
    ]
    scenario = _scene(server, steps)
    _side(scenario, "alliance")
    pin_me = {"image": shas[0], "slot": "hero", **_one(NEWER)}
    pin_side = {"image": shas[0], "slot": "background", "faction": "alliance"}
    unpin_me = {"slot": "hero", **_one(NEWER)}
    unpin_side = {"slot": "background", "faction": "alliance"}
    # The real CLI, through the real server, takes each run the page sends.
    runs = [
        _add(scenario, server, ["art", "pin"], pin_me),
        _add(scenario, server, ["art", "pin"], pin_side),
        _add(scenario, server, ["art", "unpin"], unpin_me),
        _add(scenario, server, ["art", "unpin"], unpin_side),
    ]
    assert [r["exit_code"] for r in runs] == [0, 0, 0, 0], [r["stderr"] for r in runs]
    reports = [json.loads(r["stdout"]) for r in runs]
    assert [r["changed"] for r in reports] == [True, True, True, True]
    assert reports[0]["scope"] == f"character:{NEWER}"
    assert reports[1]["scope"] == "faction:alliance"
    assert ArtStore().art().pins == []
    out = _drive(tmp_path / "node", scenario)
    *_, me, side, un_me, un_side = _pickers(out)
    for step, command, params in (
        (me, ["art", "pin"], pin_me),
        (side, ["art", "pin"], pin_side),
        (un_me, ["art", "unpin"], unpin_me),
        (un_side, ["art", "unpin"], unpin_side),
    ):
        bodies = _art_bodies(step["newRequests"])
        assert bodies[0] == {"command": command, "params": params}
        # Then the art is read again: every card's, and the character's.
        assert _refreshed(step["newRequests"])[:2] == [SHOW, SHOW]
        assert all(b["command"] in (SHOW, FILL) for b in bodies[1:])
        assert step["picker"]["note"] == ""
        assert all(r["url"] == "/api/run" for r in step["newRequests"])
    assert side["picker"]["sideHidden"] == [False, False]


def _thumbs() -> dict[str, str]:
    """Constructed images in the real store: a SteamGridDB hero and logo
    kept as thumbnails, and one from the game folder."""
    store = ArtStore()

    def put(tag: str, **kw: Any) -> str:
        return store.put(_png(tag), _Sniff(), **kw).entry.sha256

    return {
        "hero": put("t-hero", source="steamgriddb", author="T", asset_id="hero-50", thumb=True),
        "logo": put("t-logo", source="steamgriddb", author="T", asset_id="logo-51", thumb=True),
        "install": put("t-install", source="install"),
    }


@pytest.mark.parametrize(
    ("image", "slot", "tile", "level", "fills"),
    [
        ("hero", "hero", 0, "full", 1),  # a thumbnail to a large slot: one fill
        ("install", "hero", 1, "full", 0),  # the game folder's picture: none
        ("logo", "crest", 0, "full", 0),  # a thumbnail to a small slot: none
        ("hero", "hero", 0, "install", 0),  # below level full: none
    ],
    ids=["thumb-large", "install-large", "thumb-small", "thumb-level-install"],
)
def test_pinning_a_thumbnail_to_a_large_slot_runs_one_fill_constructed(
    server: Any,
    home: Path,
    timed: Path,
    tmp_path: Path,
    image: str,
    slot: str,
    tile: int,
    level: str,
    fills: int,
) -> None:
    """M23-17: a SteamGridDB thumbnail pinned to the background, banner or
    logo stands for its full size, so that pin click, and only it, runs one
    `art fill` for the character shown; never for the game folder's
    picture, a small slot, or below level full."""
    shas = _thumbs()
    steps = [*OPEN, {"picker": {"slot": slot, "tile": tile, "press": "pin-me"}}]
    scenario = _scene(server, steps)
    _side(scenario, "horde", level)
    pin = {"image": shas[image], "slot": slot, **_one(NEWER)}
    assert _add(scenario, server, ["art", "pin"], pin)["exit_code"] == 0
    out = _drive(tmp_path / "node", scenario)
    pressed = _pickers(out)[-1]
    bodies = _art_bodies(pressed["newRequests"])
    assert bodies[0] == {"command": ["art", "pin"], "params": pin}
    fill = {"command": FILL, "params": _one(NEWER)}
    assert bodies.count(fill) == fills, bodies
    assert not any(b["params"].get("choices") for b in bodies)


def test_no_side_hides_the_side_buttons_and_pins_nothing_constructed(
    server: Any,
    home: Path,
    timed: Path,
    tmp_path: Path,
) -> None:
    _stock(home)
    steps = [*OPEN, {"picker": {"tile": 0, "slot": "hero", "press": "pin-side"}}]
    scenario = _scene(server, steps)
    _side(scenario, None)
    out = _drive(tmp_path / "node", scenario)
    opened, pressed = _pickers(out)[1:]
    assert opened["picker"]["sideHidden"] == [True, True]
    assert pressed["newRequests"] == []


def test_pin_with_no_tile_chosen_runs_nothing(
    server: Any,
    home: Path,
    timed: Path,
    tmp_path: Path,
) -> None:
    _stock(home)
    scenario = _scene(server, [*OPEN, {"picker": {"slot": "hero", "press": "pin-me"}}])
    out = _drive(tmp_path / "node", scenario)
    assert _pickers(out)[-1]["newRequests"] == []


def test_a_refused_pin_says_why_as_text_constructed(
    server: Any,
    home: Path,
    timed: Path,
    tmp_path: Path,
) -> None:
    shas = _stock(home)
    steps = [*OPEN, {"picker": {"tile": 0, "slot": "hero", "press": "pin-me"}}]
    scenario = _scene(server, steps)
    params = {"image": shas[0], "slot": "hero", **_one(NEWER)}
    scenario["runs"].append(
        {
            "command": ["art", "pin"],
            "params": params,
            "stdout": "",
            "exit_code": 1,
            "stderr": "wowlab: <b>no</b>\u202e",
        }
    )
    out = _drive(tmp_path / "node", scenario)
    assert _pickers(out)[-1]["picker"]["note"] == "wowlab: <b>no</b>\u27e8U+202E\u27e9"


def test_the_level_control_runs_art_level(
    server: Any,
    timed: Path,
    tmp_path: Path,
) -> None:
    steps = [*OPEN, {"picker": {"level": "off"}}, {"picker": {"level": "everything"}}]
    scenario = _scene(server, steps)
    run = _add(scenario, server, ["art", "level"], {"level": "off"})
    assert run["exit_code"] == 0 and json.loads(run["stdout"]) == {"level": "off", "changed": True}
    out = _drive(tmp_path / "node", scenario)
    opened, off, bad = _pickers(out)[1:]
    assert opened["picker"]["level"] == "full"
    bodies = _art_bodies(off["newRequests"])
    assert bodies[0] == {"command": ["art", "level"], "params": {"level": "off"}}
    assert [b["command"] for b in bodies[1:3]] == [SHOW, SHOW]
    # A value that is not one of the three runs nothing.
    assert bad["newRequests"] == []


def test_another_character_closes_the_picker(
    server: Any,
    timed: Path,
    tmp_path: Path,
) -> None:
    steps = [*OPEN, {"pick": 1}, {"picker": {}}]
    out = _drive(tmp_path / "node", _scene(server, steps))
    assert _pickers(out)[-1]["picker"]["pickHidden"] is True


def test_the_constructed_images_hash_their_bytes(home: Path) -> None:
    shas = _stock(home)
    assert shas[0] == hashlib.sha256(_png("a1")).hexdigest()
