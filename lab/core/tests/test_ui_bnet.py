"""Blizzard profiles in `wowlab ui` (M22-11, ADR-0040 (2); M25-07).

A crew player has a panel (`bnet-crew-*`): opening the player runs nothing;
Show the saved profile runs `blizzard show`, and Fetch from Blizzard,
offered only when an API client is kept, runs `blizzard fetch`. The
Character page has no panel since M25-07: after its other reads it runs
`blizzard show` (what earlier fetches saved; no request to the armory),
whose portrait fills the banner's mark, whose gear, when it differs from the
files', gives one line under the gear, and whose times go under Where this
comes from; "Fetch from Blizzard", beside the profile links and shown only
when an API client is kept, runs `blizzard fetch` on its click.

Driven under Node with the harnesses of `test_ui_character_page.py` (the
Character page) and `test_ui_crew.py` (the Crew tab over the real server):
HTML sinks throw, attributes outside a closed set and elements such as `a`,
`img` and `script` are trapped, and every request is recorded. The
`blizzard` runs' output is **constructed**: the report the real CLI's
models make (`cli.BlizzardProfileReport`) from the constructed replies of
`test_bnet.py` (provenance there), since no test asks Blizzard anything
(ADR-0012). Cases labelled `constructed` also put hostile words in it. Nothing
reads or writes a real install.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
import test_bnet as recorded
import test_ui_account as hub_tab
import test_ui_character_page as page_tab
import test_ui_crew as crew_tab
import test_ui_home as home_tab
from test_ui_explorer import _node, _page_ids

from wowlab_core import bnet, cli, pictures, ui

both = page_tab.both
home = page_tab.home
server = page_tab.server
crew_at = crew_tab.crew_at
FOREVER = page_tab.FOREVER
SHOW = ["blizzard", "show"]
FETCH = ["blizzard", "fetch"]
CHAR_PARAMS = {"name": "Sandgraal-Rizzen", "flavor": FOREVER}
RLO = chr(0x202E)
ICON_ORIGIN = pictures.ICON_ORIGIN + "/"
_TEMPLATES = Path(ui.__file__).resolve().parent / "templates"

_STEPS = r"""
      } else if (step.bnet !== undefined) {
        const before = requests.length;
        const where = step.where || "char";
        if (step.bnet === "show") { ids["bnet-" + where + "-show"].fire("click"); await tick(); await tick(); }
        if (step.bnet === "fetch") { ids["bnet-" + where + "-fetch"].fire("click"); await tick(); await tick(); }
        const view = where === "char" ? charBnetView() : bnetView(where);
        out.steps.push(Object.assign(view, { newRequests: requests.slice(before) }));
"""

_VIEW = r"""
// The Character page's armory parts (M25-07): the Fetch row, the line under
// the gear and its slots, the source list and the banner's mark.
function charBnetView() {
  const status = ids["bnet-char-status"];
  const slots = ids["char-armory-diff-slots"];
  return {
    where: "char",
    fetchHidden: ids["char-bnet"].hidden,
    status: status.textContent,
    statusError: has(status, "error"),
    sources: ids["char-sources"].all().filter((e) => has(e, "roster-source")).map((e) => e.textContent),
    // The armory's line of Where this comes from: its static words name the
    // site (the stand-in DOM keeps no static text), its span the times.
    armory: { hidden: ids["char-armory-source"].hidden, text: ids["char-armory-source-text"].textContent },
    // The guild line (M21-04), the armory's when the record names none.
    guild: { hidden: ids["char-guild"].hidden, text: ids["char-guild-text"].textContent,
      link: ids["char-guild-link"].textContent },
    diff: { hidden: ids["char-armory-diff"].hidden, line: ids["char-armory-diff-line"].textContent,
      slots: slots.children.map((c) => c.textContent) },
    mark: markView(),
    drawn: slots.all().map((e) => ({ tag: e.tagName, cls: e.className, id: e.id, title: e.title,
      attrs: Object.keys(e.attrs), href: e.href === undefined ? null : String(e.href),
      src: e.src === undefined ? null : String(e.src) })),
  };
}
function markView() {
  return { cls: ids["char-mark"].className, imgs: ids["char-mark"].children.filter((c) => c.tagName === "img")
    .map((img) => ({ src: img.src === undefined ? null : String(img.src), hidden: img.hidden, alt: img.alt,
      referrer: img.referrerPolicy === undefined ? null : img.referrerPolicy })) };
}
function bnetView(where) {
  const id = (s) => ids["bnet-" + where + "-" + s];
  const drawn = [];
  for (const s of ["lines", "gear", "portrait", "status"]) drawn.push(...id(s).all());
  return {
    where: where,
    showDisabled: id("show").disabled,
    fetchHidden: id("fetch").hidden,
    status: id("status").textContent,
    statusError: has(id("status"), "error"),
    lines: id("lines").children.map((c) => c.textContent),
    gear: id("gear").children.map((c) => c.textContent),
    portraitHidden: id("portrait").hidden,
    portraitChildren: id("portrait").children.length,
    // The character banner's mark (M25-03): its class and picture.
    mark: markView(),
    drawn: drawn.map((e) => ({ tag: e.tagName, cls: e.className, id: e.id, title: e.title,
      attrs: Object.keys(e.attrs), href: e.href === undefined ? null : String(e.href),
      src: e.src === undefined ? null : String(e.src) })),
  };
}
"""


def _report(
    *, configured: bool, fetched: bool = False, profile: bnet.BnetProfile | None = None
) -> str:
    return cli.BlizzardProfileReport(
        configured=configured,
        setup=None if configured else bnet.SETUP_WORDS,
        game="forever",
        region="us",
        name="Sandgraal Rizzen",
        fetched=fetched,
        saved_fetches=0 if profile is None else 1,
        profile=profile,
    ).model_dump_json()


def _profile(**over: Any) -> bnet.BnetProfile:
    """The profile the CLI builds from the constructed replies."""
    game = bnet.game_for_version("1.60.1.70888")
    assert game is not None
    send = recorded.Recorded(recorded.answers(**over))
    profile, _ = bnet.fetch_profile(
        recorded.creds(), game, "us", recorded.NAME, send=send, now=recorded.clock(recorded.T0)
    )
    return profile


def _run(command: list[str], params: dict[str, Any], stdout: str, code: int = 0) -> dict[str, Any]:
    return {"command": command, "params": params, "stdout": stdout, "exit_code": code, "stderr": ""}


# ─── the Character page ──────────────────────────────────────────────────────


def _char_harness() -> str:
    text = page_tab._harness()
    assert text.count(home_tab._ANCHOR) == 1 and text.count(home_tab._VIEW_ANCHOR) == 1
    text = text.replace(home_tab._VIEW_ANCHOR, _VIEW + home_tab._VIEW_ANCHOR, 1)
    return text.replace(home_tab._ANCHOR, _STEPS.lstrip("\n") + home_tab._ANCHOR, 1)


def _char_drive(folder: Path, scenario: dict[str, Any]) -> dict[str, Any]:
    original = hub_tab._harness
    hub_tab._harness = _char_harness
    try:
        return hub_tab._drive(folder, scenario)
    finally:
        hub_tab._harness = original


def _bnet_steps(out: dict[str, Any]) -> list[dict[str, Any]]:
    return [s for s in out["steps"] if "fetchHidden" in s]


def _blizzard_bodies(out: dict[str, Any]) -> list[dict[str, Any]]:
    bodies = []
    for request in out["requests"]:
        assert request["url"].startswith(("/api/commands", "/api/run")), request
        body = request["body"]
        if body is not None and body["command"][0] == "blizzard":
            bodies.append(body)
    return bodies


def _inert(view: dict[str, Any]) -> None:
    """Everything the panel drew is plain text: no link, picture, id or
    attribute, and only its own classes."""
    for e in view["drawn"]:
        assert e["tag"] in {"li", "span", "#text"}, e
        assert e["cls"] in {"", "bnet-url"}, e
        assert e["id"] == "" and e["title"] == "" and e["attrs"] == [], e
        assert e["href"] is None and e["src"] is None, e
    assert view["portraitHidden"] is True and view["portraitChildren"] == 0


def _char_inert(view: dict[str, Any]) -> None:
    """The slots under the armory's line are plain text: no link, picture,
    id, class or attribute."""
    for e in view["drawn"]:
        assert e["tag"] in {"li", "#text"}, e
        assert e["cls"] == "" and e["id"] == "" and e["title"] == "" and e["attrs"] == [], e
        assert e["href"] is None and e["src"] is None, e


def _armory_gear(gear: dict[str, Any]) -> list[bnet.BnetItem]:
    """Constructed: the armory's gear as the files hold it, slot for slot,
    each slot's type the report's slot name in the armory's form."""
    return [
        bnet.BnetItem(
            slot=s["slot_name"].upper().replace(" ", "_"),
            slot_name=s["slot_name"],
            item_id=s["item_id"],
            name=s["name"],
            item_level=s["item_level"],
        )
        for s in gear["slots"]
        if s["item_id"] is not None
    ]


def _with_gear(profile: bnet.BnetProfile, items: list[bnet.BnetItem]) -> bnet.BnetProfile:
    return profile.model_copy(update={"equipment": items})


def _older(gear: dict[str, Any], profile: bnet.BnetProfile) -> str:
    """The words the line adds when the armory's gear was fetched before the
    file was last written (M25-07, round 1)."""
    fetched = profile.equipment_state.fetched_at
    assert fetched is not None
    at = datetime.fromisoformat(fetched.replace("Z", "+00:00")).timestamp()
    return ", from a fetch made before your last save" if at * 1e9 < gear["mtime_ns"] else ""


def test_without_an_api_client_the_sources_say_how_and_no_fetch_is_offered_constructed(
    server: Any, both: Path, tmp_path: Path
) -> None:
    scenario = page_tab._scenario(server, [{"bnet": "look"}])
    scenario["runs"].append(_run(SHOW, CHAR_PARAMS, _report(configured=False)))
    out = _char_drive(tmp_path / "node", scenario)
    (looked,) = _bnet_steps(out)
    # Opening the character read the save once, after its other reads, with
    # no click; nothing asked the armory.
    assert _blizzard_bodies(out) == [{"command": SHOW, "params": CHAR_PARAMS}]
    assert looked["fetchHidden"] is True and looked["status"] == ""
    assert looked["armory"] == {"hidden": False, "text": "nothing fetched yet. " + bnet.SETUP_WORDS}
    assert "develop.battle.net" in looked["armory"]["text"]
    assert looked["diff"] == {"hidden": True, "line": "", "slots": []}
    assert not out["traps"]


def test_the_saved_gear_matching_the_files_says_nothing_then_fetch_shows_the_slot_constructed(
    server: Any, both: Path, tmp_path: Path
) -> None:
    scenario = page_tab._scenario(server, [{"bnet": "look"}, {"bnet": "fetch"}])
    gear = page_tab._report(scenario, page_tab.GEAR)
    same = _armory_gear(gear)
    assert len(same) >= 2, "the capture's warlock wears something"
    changed = [
        same[0].model_copy(update={"item_id": 999001, "name": "Armory Hat", "item_level": 40})
    ]
    profile = _with_gear(_profile(), same)
    later = _with_gear(_profile(), changed + same[1:])
    scenario["runs"].append(_run(SHOW, CHAR_PARAMS, _report(configured=True, profile=profile)))
    scenario["runs"].append(
        _run(FETCH, CHAR_PARAMS, _report(configured=True, fetched=True, profile=later))
    )
    out = _char_drive(tmp_path / "node", scenario)
    looked, fetched = _bnet_steps(out)
    assert _blizzard_bodies(out) == [
        {"command": SHOW, "params": CHAR_PARAMS},
        {"command": FETCH, "params": CHAR_PARAMS},
    ]
    # The same gear on both sides: no line.
    assert looked["fetchHidden"] is False and looked["status"] == ""
    assert looked["diff"]["hidden"] is True
    when = "fetched 2026-11-24 18:00 UTC"
    assert looked["armory"] == {
        "hidden": False,
        "text": f"profile {when}; gear {when}; portrait {when}; guild {when}.",
    }
    # One slot differs after the fetch: one line, opened to that slot.
    first = gear["slots"][0]
    assert fetched["diff"]["hidden"] is False
    older = _older(gear, later)
    assert fetched["diff"]["line"] == (
        f"shows 1 slot different from your last save{older} ({when})"
    )
    assert fetched["diff"]["slots"] == [
        f"{first['slot_name']}: the armory shows Armory Hat (item level 40); your last save, "
        f"{first['name']} (item level {first['item_level']})"
    ]
    assert fetched["status"] == "" and fetched["statusError"] is False
    _char_inert(fetched)
    assert not out["traps"]


def test_gear_only_on_one_side_is_a_slot_of_its_own_constructed(
    server: Any, both: Path, tmp_path: Path
) -> None:
    """Constructed: the armory lacks the files' last item and holds one the
    files lack in a slot type the report does not name and no family shares;
    each is a slot, worded by what the other side holds there."""
    scenario = page_tab._scenario(server, [{"bnet": "look"}])
    gear = page_tab._report(scenario, page_tab.GEAR)
    same = _armory_gear(gear)
    extra = bnet.BnetItem(slot="RELIC_X", slot_name="Relic X", item_id=999002, name="Flag")
    profile = _with_gear(_profile(), [*same[:-1], extra])
    scenario["runs"].append(_run(SHOW, CHAR_PARAMS, _report(configured=True, profile=profile)))
    out = _char_drive(tmp_path / "node", scenario)
    (looked,) = _bnet_steps(out)
    last = [s for s in gear["slots"] if s["item_id"] is not None][-1]
    assert looked["diff"]["line"].startswith("shows 2 slots different from your last save")
    assert looked["diff"]["slots"] == [
        # The save holds no item at all in that slot type: not "nothing".
        "Relic X: the armory shows Flag; not in your last save",
        # The armory holds nothing in that slot: it really is empty there.
        f"{last['slot_name']}: the armory shows nothing; your last save, "
        f"{last['name']} (item level {last['item_level']})",
    ]
    _char_inert(looked)


def test_an_armory_slot_type_the_table_does_not_use_pairs_by_its_name_constructed(
    server: Any, both: Path, tmp_path: Path
) -> None:
    """Constructed (code review of round 1): the armory types the shirt
    `BODY`; its slot name "Shirt" pairs it with the save's Shirt."""
    scenario = page_tab._scenario(server, [{"bnet": "look"}])
    gear = page_tab._report(scenario, page_tab.GEAR)
    first = gear["slots"][0]
    gear["slots"] = [s for s in gear["slots"] if s["slot"] != 4]
    gear["empty_slots"] = [s for s in gear["empty_slots"] if s["slot"] != 4]
    gear["slots"].append(dict(first, slot=4, slot_name="Shirt", item_id=900010, name="Old Shirt"))
    page_tab._edit(scenario, page_tab.GEAR, gear)
    rest = [i for i in _armory_gear(gear) if i.slot != "SHIRT"]
    shirt = bnet.BnetItem(slot="BODY", slot_name="Shirt", item_id=900011, name="New Shirt")
    profile = _with_gear(_profile(), [*rest, shirt])
    scenario["runs"].append(_run(SHOW, CHAR_PARAMS, _report(configured=True, profile=profile)))
    out = _char_drive(tmp_path / "node", scenario)
    (looked,) = _bnet_steps(out)
    assert looked["diff"]["line"].startswith("shows 1 slot different from your last save")
    assert looked["diff"]["slots"] == [
        f"Shirt: the armory shows New Shirt; your last save, Old Shirt (item level {first['item_level']})"
    ]


# The saved fetch's time (the recorded replies' clock), and a file written an
# hour before and an hour after it.
_FETCH_NS = int(recorded.T0.timestamp()) * 10**9
_SAVED_BEFORE_FETCH = _FETCH_NS - 3600 * 10**9
_SAVED_AFTER_FETCH = _FETCH_NS + 3600 * 10**9


def _guild_look(
    server: Any, folder: Path, profile: bnet.BnetProfile, guild: str | None, mtime_ns: int
) -> dict[str, Any]:
    scenario = page_tab._scenario(server, [{"bnet": "look"}])
    gear = page_tab._report(scenario, page_tab.GEAR)
    gear["links"] = dict(gear["links"], guild=guild, guild_link=None)
    gear["mtime_ns"] = mtime_ns
    page_tab._edit(scenario, page_tab.GEAR, gear)
    scenario["runs"].append(_run(SHOW, CHAR_PARAMS, _report(configured=True, profile=profile)))
    (looked,) = _bnet_steps(_char_drive(folder, scenario))
    guild_view: dict[str, Any] = looked["guild"]
    return guild_view


def test_the_armorys_guild_stands_in_only_when_the_record_names_none_constructed(
    server: Any, both: Path, tmp_path: Path
) -> None:
    """Code review of round 1: the guild the armory saved is shown, as text
    with no link and with its fetch time, when the record names no guild and
    was written before that fetch; a record's guild wins."""
    profile = _profile()
    # Each request ticks the recorded clock a second; the hour's margin holds.
    assert (profile.guild_state.fetched_at or "").startswith("2026-11-24T18:00:")
    looked = _guild_look(server, tmp_path / "node", profile, None, _SAVED_BEFORE_FETCH)
    assert looked == {
        "hidden": False,
        "text": "The Crew (from the armory's save, fetched 2026-11-24 18:00 UTC; no link)",
        "link": "",
    }
    # With the record's own guild, the armory's is not used.
    looked = _guild_look(server, tmp_path / "node2", profile, "Record Guild", _SAVED_AFTER_FETCH)
    assert looked["hidden"] is False
    assert "The Crew" not in looked["text"] + looked["link"]
    assert "Record Guild" in looked["text"] + looked["link"]


def test_a_save_with_no_guild_written_after_the_fetch_is_not_overruled_constructed(
    server: Any, both: Path, tmp_path: Path
) -> None:
    """Domain re-check of round 1: a save that names no guild, written after
    the armory's fetch, may mean the character left it. The armory's guild
    is then shown only as what it showed before that save."""
    looked = _guild_look(server, tmp_path / "node", _profile(), None, _SAVED_AFTER_FETCH)
    assert looked == {
        "hidden": False,
        "text": "The Crew (the armory showed this guild before your last save, which names none;"
        " no link)",
        "link": "",
    }


def test_the_line_says_a_fetch_older_than_the_save_and_only_then_constructed(
    server: Any, both: Path, tmp_path: Path
) -> None:
    """Code review of round 1: the diff line's two wordings, pinned with
    fixed times: a fetch after the save adds nothing, one before it adds
    "from a fetch made before your last save"."""
    when = "fetched 2026-11-24 18:00 UTC"
    lines = []
    for n, mtime_ns in enumerate((_SAVED_BEFORE_FETCH, _SAVED_AFTER_FETCH)):
        scenario = page_tab._scenario(server, [{"bnet": "look"}])
        gear = page_tab._report(scenario, page_tab.GEAR)
        gear["mtime_ns"] = mtime_ns
        page_tab._edit(scenario, page_tab.GEAR, gear)
        same = _armory_gear(gear)
        extra = bnet.BnetItem(slot="RELIC_X", slot_name="Relic X", item_id=999002, name="Flag")
        profile = _with_gear(_profile(), [*same[:-1], extra])
        scenario["runs"].append(_run(SHOW, CHAR_PARAMS, _report(configured=True, profile=profile)))
        (looked,) = _bnet_steps(_char_drive(tmp_path / f"node{n}", scenario))
        lines.append(looked["diff"]["line"])
    assert lines == [
        f"shows 2 slots different from your last save ({when})",
        f"shows 2 slots different from your last save, from a fetch made before your last save"
        f" ({when})",
    ]


def test_two_rings_swapped_and_one_changed_is_one_slot_constructed(
    server: Any, both: Path, tmp_path: Path
) -> None:
    """Constructed (the domain review of round 1): rings A and B saved in
    Finger 1 and 2; the armory has B in Finger 1 and C in Finger 2. One ring
    changed: one slot, paired within the finger family, and no "nothing"."""
    scenario = page_tab._scenario(server, [{"bnet": "look"}])
    gear = page_tab._report(scenario, page_tab.GEAR)
    first = gear["slots"][0]
    gear["slots"] = [s for s in gear["slots"] if s["slot"] not in (11, 12)]
    gear["empty_slots"] = [s for s in gear["empty_slots"] if s["slot"] not in (11, 12)]
    gear["slots"] += [
        dict(first, slot=11, slot_name="Finger 1", item_id=900001, name="Ring A", item_level=20),
        dict(first, slot=12, slot_name="Finger 2", item_id=900002, name="Ring B", item_level=21),
    ]
    page_tab._edit(scenario, page_tab.GEAR, gear)
    rest = [i for i in _armory_gear(gear) if i.slot not in ("FINGER_1", "FINGER_2")]
    rings = [
        bnet.BnetItem(slot="FINGER_1", slot_name="Finger 1", item_id=900002, name="Ring B"),
        bnet.BnetItem(
            slot="FINGER_2", slot_name="Finger 2", item_id=900003, name="Ring C", item_level=30
        ),
    ]
    profile = _with_gear(_profile(), [*rest, *rings])
    scenario["runs"].append(_run(SHOW, CHAR_PARAMS, _report(configured=True, profile=profile)))
    out = _char_drive(tmp_path / "node", scenario)
    (looked,) = _bnet_steps(out)
    when = "fetched 2026-11-24 18:00 UTC"
    assert looked["diff"]["line"] == (
        f"shows 1 slot different from your last save{_older(gear, profile)} ({when})"
    )
    assert looked["diff"]["slots"] == [
        "Finger 1: the armory shows Ring C (item level 30) (its Finger 2); your last save, "
        "Ring A (item level 20)"
    ]
    _char_inert(looked)


def test_hostile_words_are_text_and_a_failed_fetch_says_why_constructed(
    server: Any, both: Path, tmp_path: Path
) -> None:
    hostile = f'<img src=x onerror="alert(1)">{RLO}Hat'
    scenario = page_tab._scenario(server, [{"bnet": "look"}, {"bnet": "fetch"}])
    gear = page_tab._report(scenario, page_tab.GEAR)
    same = _armory_gear(gear)
    odd = same[0].model_copy(update={"item_id": 999003, "name": hostile})
    profile = _with_gear(_profile(), [odd, *same[1:]])
    missing = _profile(profile=recorded.reply(404))
    scenario["runs"].append(_run(SHOW, CHAR_PARAMS, _report(configured=True, profile=profile)))
    scenario["runs"].append(
        _run(FETCH, CHAR_PARAMS, _report(configured=True, fetched=True, profile=missing), code=1)
    )
    out = _char_drive(tmp_path / "node", scenario)
    looked, failed = _bnet_steps(out)
    assert '<img src=x onerror="alert(1)">⟨U+202E⟩Hat' in looked["diff"]["slots"][0]
    _char_inert(looked)
    # A fetch that ended with an error still takes its report, and says so.
    assert failed["statusError"] is True and failed["status"]
    assert failed["armory"]["text"].startswith("profile Blizzard has no public profile")
    assert not out["traps"]


@pytest.mark.parametrize(
    "stdout",
    ["not json", json.dumps({"configured": "yes"}), json.dumps([1, 2])],
    ids=["constructed: not json", "constructed: another shape", "constructed: a list"],
)
def test_a_report_of_another_shape_draws_nothing_constructed(
    server: Any, both: Path, tmp_path: Path, stdout: str
) -> None:
    """The save is read without a click, so a reply it cannot read draws
    nothing and says nothing: the page is whole without it."""
    scenario = page_tab._scenario(server, [{"bnet": "look"}])
    scenario["runs"].append(_run(SHOW, CHAR_PARAMS, stdout))
    out = _char_drive(tmp_path / "node", scenario)
    (looked,) = _bnet_steps(out)
    assert looked["statusError"] is False and looked["status"] == ""
    assert looked["fetchHidden"] is True and looked["diff"]["hidden"] is True
    assert looked["armory"] == {"hidden": True, "text": ""}
    assert not out["traps"]


# ─── the banner's portrait (M25-03) ─────────────────────────────────────────


def test_a_saved_portrait_sits_in_the_banner_frame_instead_of_the_crest_constructed(
    server: Any, both: Path, tmp_path: Path
) -> None:
    """Opening the character reads the save after its other reads (M25-07);
    the saved profile's `avatar` then fills the banner's mark, checked as a
    portrait address, with no referrer. A fetch with no portrait takes it out
    again."""
    profile = _profile()
    none = _profile(media=recorded.reply(404))
    assert none.portrait == []
    scenario = page_tab._scenario(server, [{"bnet": "look"}, {"bnet": "fetch"}])
    scenario["runs"].append(_run(SHOW, CHAR_PARAMS, _report(configured=True, profile=profile)))
    scenario["runs"].append(
        _run(FETCH, CHAR_PARAMS, _report(configured=True, fetched=True, profile=none))
    )
    out = _char_drive(tmp_path / "node", scenario)
    shown, fetched = _bnet_steps(out)
    avatar = f"{recorded.RENDER}-avatar.jpg"
    assert shown["mark"]["cls"] == "art-mark card-level mark-portrait"
    assert shown["mark"]["imgs"] == [
        {"src": avatar, "hidden": False, "alt": "", "referrer": "no-referrer"}
    ]
    # The gear's item icons aside, the one picture asked for is the avatar.
    assert [i for i in out["images"] if not i.startswith(ICON_ORIGIN)] == [avatar]
    assert fetched["mark"]["imgs"] == [] and "mark-portrait" not in fetched["mark"]["cls"]
    assert not out["traps"]


@pytest.mark.parametrize(
    "assets",
    [
        [("avatar", "https://evil.example/forever-us/character/x-avatar.jpg")],
        [("avatar", f"{recorded.RENDER}-avatar.jpg?x=1")],
        [("avatar", "http://render.worldofwarcraft.com/x-avatar.jpg")],
        [("banner", f"{recorded.RENDER}-banner.jpg")],
    ],
    ids=[
        "constructed: another host",
        "constructed: a query",
        "constructed: http",
        "constructed: a key not shown",
    ],
)
def test_a_portrait_address_the_page_refuses_leaves_the_frame_empty_constructed(
    server: Any, both: Path, tmp_path: Path, assets: list[tuple[str, str]]
) -> None:
    """The frame takes only `avatar`, `inset` or `main-raw`, and only an
    address `imageAddress` passes for a portrait; anything else, even one
    the CLI would never give, loads nothing."""
    profile = _profile().model_copy(
        update={"portrait": [bnet.BnetAsset(key=k, url=u) for k, u in assets]}
    )
    scenario = page_tab._scenario(server, [{"bnet": "look"}])
    scenario["runs"].append(_run(SHOW, CHAR_PARAMS, _report(configured=True, profile=profile)))
    out = _char_drive(tmp_path / "node", scenario)
    (shown,) = _bnet_steps(out)
    assert shown["mark"]["imgs"] == [] and "mark-portrait" not in shown["mark"]["cls"]
    assert [i for i in out["images"] if not i.startswith(ICON_ORIGIN)] == []
    assert not out["traps"]


def test_the_next_portrait_key_is_taken_when_the_first_is_missing_constructed(
    server: Any, both: Path, tmp_path: Path
) -> None:
    inset = f"{recorded.RENDER}-inset.jpg"
    profile = _profile().model_copy(
        update={
            "portrait": [
                bnet.BnetAsset(key="main-raw", url=f"{recorded.RENDER}-main-raw.png"),
                bnet.BnetAsset(key="inset", url=inset),
            ]
        }
    )
    scenario = page_tab._scenario(server, [{"bnet": "look"}])
    scenario["runs"].append(_run(SHOW, CHAR_PARAMS, _report(configured=True, profile=profile)))
    out = _char_drive(tmp_path / "node", scenario)
    (shown,) = _bnet_steps(out)
    assert [i["src"] for i in shown["mark"]["imgs"]] == [inset]
    assert not out["traps"]


def test_a_crew_profile_never_fills_the_character_banner_constructed(
    crew_at: Any, tmp_path: Path
) -> None:
    crew = crew_at(crew_tab._three())
    key = crew_tab.KEY_A
    candidates = [{"name": key}, {"name": key, "flavor": crew_tab.FLAVOR}]
    runs = [_run(SHOW, p, _report(configured=True, profile=_profile())) for p in candidates]
    steps = [{"crew_tab": True}, {"crew_open": 0}, {"bnet": "show", "where": "crew"}]
    out = _crew_drive(crew, tmp_path / "node", steps, runs)
    (shown,) = _bnet_steps(out)
    assert shown["lines"][0].startswith("Level 29 Undead Warlock")
    assert shown["mark"]["imgs"] == []


# ─── a crew player ───────────────────────────────────────────────────────────


def _crew_harness() -> str:
    text = crew_tab._harness()
    assert text.count(crew_tab._ANCHOR) == 1 and text.count(crew_tab._VIEW_ANCHOR) == 1
    text = text.replace(crew_tab._VIEW_ANCHOR, _VIEW + crew_tab._VIEW_ANCHOR, 1)
    return text.replace(crew_tab._ANCHOR, _STEPS.lstrip("\n") + crew_tab._ANCHOR, 1)


def _crew_drive(
    crew: Any, folder: Path, steps: list[dict[str, Any]], runs: list[dict[str, Any]]
) -> dict[str, Any]:
    """`test_ui_crew._drive`, with `runs` for the stand-in (the blizzard
    runs; every crew run still goes to the real server)."""
    folder.mkdir(parents=True, exist_ok=True)
    scenario = {
        "ids": _page_ids(),
        "sep": os.sep,
        "commands": {"commands": crew_tab._commands(crew.server), "home": "", "sep": os.sep},
        "first_flavor": crew_tab.FLAVOR,
        "trees": {},
        "explains": {},
        "runs": runs,
        "held": [],
        "steps": steps,
        "crew_server": f"http://127.0.0.1:{crew.server.port}",
        "crew_token": crew.server.token,
        "outcomes": {
            str(code): ui._outcome(ui._Run(code, [], [], False, False), None) for code in range(4)
        },
    }
    harness = folder / "m22-11-harness.js"
    harness.write_text(_crew_harness(), encoding="utf-8")
    data = folder / "m22-11-scenario.json"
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


def test_a_crew_player_gets_the_panel_on_a_click_only_constructed(
    crew_at: Any, tmp_path: Path
) -> None:
    crew = crew_at(crew_tab._three())
    key = crew_tab.KEY_A
    candidates = [{"name": key}, {"name": key, "flavor": crew_tab.FLAVOR}]
    profile = _profile()
    runs = [_run(SHOW, p, _report(configured=True, profile=profile)) for p in candidates]
    steps = [
        {"crew_tab": True},
        {"crew_open": 0},
        {"bnet": "look", "where": "crew"},
        {"bnet": "show", "where": "crew"},
    ]
    out = _crew_drive(crew, tmp_path / "node", steps, runs)
    opened = out["steps"][1]
    assert opened["player"]["hidden"] is False
    looked, shown = _bnet_steps(out)
    assert looked["showDisabled"] is False and looked["lines"] == []
    bodies = _blizzard_bodies(out)
    assert len(bodies) == 1 and bodies[0]["command"] == SHOW
    assert bodies[0]["params"] in candidates
    assert shown["lines"][0].startswith("Level 29 Undead Warlock")
    assert shown["fetchHidden"] is False
    _inert(shown)


# ─── the markup and the script ───────────────────────────────────────────────


def _section() -> str:
    script = (_TEMPLATES / "page.js").read_text(encoding="utf-8")
    start = script.index("// ─── armory profiles (M22-11) ───")
    return script[start : script.index("// ─── the account hub", start)]


def test_the_panels_run_only_blizzard_show_and_fetch_and_draw_text_only() -> None:
    body = _section()
    code = "\n".join(line for line in body.splitlines() if not line.strip().startswith("//"))
    # The crew panel's two runs, its Compare gear (M25-33), then the
    # character page's (M25-07).
    assert re.findall(r"runJson\(\[([^\]]*)\]", code) == [
        '"blizzard", "fetch"',
        '"blizzard", "show"',
        '"blizzard", "compare"',
        '"blizzard", "fetch"',
        '"blizzard", "show"',
    ]
    # The file map's words stay out of the script (test_ui_explorer.py).
    assert "Blizzard" not in code
    for sink in (
        "innerHTML",
        "outerHTML",
        "insertAdjacentHTML",
        "setAttribute",
        ".href",
        ".src",
        "dataset",
        "eval(",
    ):
        assert sink not in code, sink
    script = (_TEMPLATES / "page.js").read_text(encoding="utf-8")
    # Opening a player only remembers the name; a character's save is read
    # as the last of its pick's reads (M25-07), and fetched only on a click.
    assert script.count('bnetFor("crew", ') == 1 and script.count("charBnetFor(") == 2
    assert script.count('runBnet("crew", "show")') == 1
    assert script.count('runBnet("crew", "fetch")') == 1
    assert script.count('runCharBnet("show")') == 1 and script.count('runCharBnet("fetch")') == 1


def test_the_panels_are_static_markup_with_no_link_or_picture() -> None:
    page = (_TEMPLATES / "page.html").read_text(encoding="utf-8")
    start = page.index('<section id="bnet-crew-panel"')
    part = page[start : page.index("</section>", start)]
    assert "<a " not in part and "<img" not in part and "href" not in part and "src=" not in part
    assert '<button id="bnet-crew-fetch" type="button" hidden>' in part
    assert '<button id="bnet-crew-show" type="button" disabled>' in part
    # M25-07: the Character page has no panel; its Fetch sits in a row of its
    # own after the profile links, and the armory's gear line under the gear.
    assert 'id="bnet-char-panel"' not in page and 'id="bnet-char-show"' not in page
    row = page[
        page.index('<p id="char-bnet"') : page.index("</p>", page.index('<p id="char-bnet"'))
    ]
    assert row.startswith('<p id="char-bnet" class="char-profiles char-bnet" hidden>')
    assert (
        '<button id="bnet-char-fetch" class="link-button" type="button">Fetch from Blizzard</button>'
        in row
    )
    assert "<a " not in row and "<img" not in row
    assert page.index('id="char-profiles"') < page.index('id="char-bnet"')
    diff = page[
        page.index('<details id="char-armory-diff"') : page.index(
            "</details>", page.index('<details id="char-armory-diff"')
        )
    ]
    assert "<a " not in diff and "<img" not in diff and "href" not in diff
    # The site named at first use in each line, the comparison's limit said,
    # and the armory's possible lag under Where this comes from (round 1).
    assert '<summary>Blizzard\'s armory <span id="char-armory-diff-line"></span></summary>' in diff
    assert (
        "Compared by item id only; a different suffix or enchant of the same item is not counted."
        in diff
    )
    source = page[page.index('<p id="char-armory-source"') :]
    source = source[: source.index("</p>")]
    assert '>Blizzard\'s armory, <span id="char-armory-source-text"></span> It shows' in source
    assert "usually after a logout, and may lag." in source


def test_the_csp_is_unchanged_by_the_panels(server: Any) -> None:
    csp = page_tab.first_stage._page(server).headers["Content-Security-Policy"]
    # M22-10: the picture hosts are in `img-src` only (test_ui_pictures.py).
    rest = re.sub(r"img-src [^;]*", "", csp)
    assert "blizzard" not in csp.lower() and "worldofwarcraft" not in rest.lower()
    assert "https:" not in rest and "zamimg" not in rest
    assert "connect-src 'self'" in csp and "default-src 'none'" in csp


def test_login_and_logout_are_not_offered_from_the_page(server: Any) -> None:
    listed = {tuple(c["path"]): c for c in crew_tab._commands(server)}
    assert listed[("blizzard", "login")]["excluded"] == (
        "the API client's secret is typed in a terminal, not into a page"
    )
    # Logout removes the kept client in one run, with no confirm step.
    assert listed[("blizzard", "logout")]["excluded"] == (
        "removing the API client is offered on the command line only"
    )
    for leaf in (
        ("blizzard", "show"),
        ("blizzard", "fetch"),
        ("blizzard", "status"),
    ):
        assert listed[leaf]["excluded"] is None, leaf
