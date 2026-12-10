"""The character page's site buttons and the linked sites' icons (M25-05,
ADR-0045).

Three parts:

- **The files.** `ui/site_icons/` holds exactly `icons.toml`, `NOTICE` and
  the icons `icons.toml` lists, each PNG or ICO by its first bytes, at most
  16 KiB, held to the sha256 its provenance row records; every site of
  `link_sites.toml` has a row, an icon or the reason it has none.
- **The route.** `GET /site-icon/<site>.<png|ico>` answers a shipped icon
  without the session key, with its fixed type; an unknown site, a wrong
  extension, any query, another origin and every other method are refused.
  The servers run on a planted Click tree (`test_ui_server.py`); none runs
  a command.
- **The page.** Driven under Node on the Character tab's harness of
  `test_ui_char_links.py` (the stand-in DOM: `<a>` cannot be created, an
  `img`'s `src` outside the server's own listed icon paths is trapped), fed
  what the real CLI printed through the real server for the M15-01 capture.
  Cases labelled `constructed` give `char gear`'s report every link, none,
  or a hostile `site_icons`. Each link that was shown before is still its
  own static link with the same address; a missing address hides its
  button.

Nothing reads or writes a real install, and nothing here fetches an icon.
"""

from __future__ import annotations

import hashlib
import re
import tomllib
from pathlib import Path
from typing import Any

import pytest
import test_ui_char_links as char_links
import test_ui_server as srv
from test_ui_char_links import ARMORY, FT, JOURNEY, RAIDERIO, _drive, _link, _views, _with

from wowlab_core import links, ui

recorder = srv.recorder
planted = srv.planted
home = char_links.home
server = char_links.server
forever = char_links.forever

ICONS = Path(ui.__file__).resolve().parent / "site_icons"
_TEMPLATES = Path(ui.__file__).resolve().parent / "templates"
# The icons shipped on 2026-12-06 (M25-05), by site: file and sha256, as
# icons.toml records them. A changed byte, file or row fails here.
SHIPPED = {
    "blizzard": (
        "blizzard.png",
        "161a3e6571ce6bbc6134ced4643a4b6281e97f8223dc7580a6197b33aeee51d5",
    ),
    "raiderio": (
        "raiderio.ico",
        "821375cb9adc69c2011e1a509f56eef1ffbb66979527b432709f1f79c3c24307",
    ),
    "wowhead": (
        "wowhead.png",
        "f1e217cebb9670de6d9da79d5344dbf893e4654255b17b1ec4d4de694acdf12f",
    ),
    "wowsims": (
        "wowsims.ico",
        "4d90b529c71f11aefd6aacb316237bdfd08e3bf9697e84fc74ca3510933f7411",
    ),
    "wowforeverbuilds": (
        "wowforeverbuilds.png",
        "a4009f9eba6bcd8939271ac5523920b76f28e733fbf02a4b7228c979a390e068",
    ),
}
GLYPH_SITES = {"journey", "purist", "forevertwinking"}


def _table() -> dict[str, Any]:
    return tomllib.loads((ICONS / "icons.toml").read_text(encoding="utf-8"))


# ─── the files ───────────────────────────────────────────────────────────────


def test_the_folder_holds_only_the_listed_icons_and_their_papers() -> None:
    names = {p.name for p in ICONS.iterdir()}
    assert names == {"icons.toml", "NOTICE"} | {file for file, _ in SHIPPED.values()}


def test_each_icon_is_its_recorded_bytes_and_a_small_png_or_ico() -> None:
    table = _table()
    assert set(table["icons"]) == set(SHIPPED)
    for site, (file, sha) in SHIPPED.items():
        row = table["icons"][site]
        data = (ICONS / file).read_bytes()
        assert row["file"] == file and row["sha256"] == sha, site
        assert hashlib.sha256(data).hexdigest() == sha, site
        assert len(data) <= ui.SITE_ICON_MAX_BYTES, site
        if file.endswith(".png"):
            assert data.startswith(b"\x89PNG\r\n\x1a\n") and row["type"] == "image/png", site
        else:
            assert data[:4] == b"\x00\x00\x01\x00" and row["type"] == "image/x-icon", site
        for key in ("page", "source", "taken"):
            assert isinstance(row[key], str) and row[key], (site, key)
        assert row["taken"] == "2026-12-06"
        assert row["source"].startswith("https://"), site
        assert b"<svg" not in data.lower(), site


def test_every_linked_site_has_an_icon_or_says_why_not() -> None:
    table = _table()
    sites = set(links.origins())
    assert set(table["icons"]) | set(table["none"]) == sites
    assert not set(table["icons"]) & set(table["none"])
    assert set(table["none"]) >= GLYPH_SITES
    assert all(isinstance(row["why"], str) and row["why"] for row in table["none"].values())


def test_the_notice_names_each_icon_as_its_owners_mark() -> None:
    notice = (ICONS / "NOTICE").read_text(encoding="utf-8")
    assert "not covered by wowlab's licence" in notice
    for file, _ in SHIPPED.values():
        assert re.search(rf"^{re.escape(file)} ", notice, re.MULTILINE), file


# ─── the route ───────────────────────────────────────────────────────────────


@pytest.mark.parametrize("method", ["GET", "HEAD"])
@pytest.mark.parametrize("site", sorted(SHIPPED))
def test_a_known_site_icon_needs_no_session(
    planted: Any, recorder: srv.Recorder, method: str, site: str
) -> None:
    file, _ = SHIPPED[site]
    reply = srv._send(planted, method, f"/site-icon/{file}")
    assert reply.status == 200
    kind = "image/png" if file.endswith(".png") else "image/x-icon"
    assert reply.all("Content-Type") == [kind]
    assert reply.body == ((ICONS / file).read_bytes() if method == "GET" else b"")
    assert reply.all("Cross-Origin-Resource-Policy") == ["same-origin"]
    assert reply.all("X-Content-Type-Options") == ["nosniff"]
    assert len(reply.all("Content-Security-Policy")) == 1
    assert reply.all("Set-Cookie") == []
    assert [k for k, _ in reply.headers if k.lower().startswith("access-control-")] == []
    assert recorder.calls() == []


def test_the_csp_names_no_new_picture_host(planted: Any) -> None:
    reply = srv._send(planted, "GET", "/site-icon/blizzard.png")
    (csp,) = reply.all("Content-Security-Policy")
    (img_src,) = [d.strip() for d in csp.split(";") if d.strip().startswith("img-src ")]
    # M25-43 added `blob:` (ADR-0034's amendment), not a host.
    assert img_src == "img-src 'self' " + " ".join(ui._image_origins().values()) + " blob:"
    for origin in links.origins().values():
        assert origin not in csp


@pytest.mark.parametrize(
    "path",
    [
        "/site-icon/journey.png",  # a linked site with no shipped icon
        "/site-icon/purist.ico",
        "/site-icon/evil.png",  # no such site
        "/site-icon/blizzard.ico",  # a known site, another extension
        "/site-icon/raiderio.png",
        "/site-icon/icons.png",
        "/site-icon/notice.ico",
    ],
    ids=lambda p: f"constructed: {p}",
)
def test_an_unknown_site_or_extension_is_not_found(
    planted: Any, recorder: srv.Recorder, path: str
) -> None:
    reply = srv._send(planted, "GET", path)
    assert (reply.status, reply.error()) == (404, "not_found")
    reply = srv._send(planted, "GET", srv._target(planted, path))
    assert reply.status in (400, 404)
    assert recorder.calls() == []


@pytest.mark.parametrize(
    "path",
    [
        "/site-icon/../templates/page.js",
        "/site-icon/blizzard.png/",
        "/site-icon/BLIZZARD.png",
        "/site-icon/blizzard.PNG",
        "/site-icon/blizzard.svg",
        "/site-icon/icons.toml",
        "/site-icon/NOTICE",
        "/site-icon/blizzard%2epng",
        "/site-icon/",
    ],
    ids=lambda p: f"constructed: {p}",
)
def test_any_other_path_needs_the_key_and_is_not_found(planted: Any, path: str) -> None:
    reply = srv._send(planted, "GET", path)
    assert (reply.status, reply.error()) == (403, "token")
    reply = srv._send(planted, "GET", srv._target(planted, path))
    assert (reply.status, reply.error()) == (404, "not_found")


def test_a_query_or_fragment_is_refused(planted: Any) -> None:
    for target in (
        "/site-icon/blizzard.png?",
        "/site-icon/blizzard.png?x=1",
        "/site-icon/blizzard.png#x",
        srv._target(planted, "/site-icon/blizzard.png"),
    ):
        reply = srv._send(planted, "GET", target)
        assert (reply.status, reply.error()) == (400, "bad_request"), target
        assert reply.body != (ICONS / "blizzard.png").read_bytes()


def test_another_origin_or_host_is_refused(planted: Any) -> None:
    port = srv._port(planted)
    reply = srv._send(planted, "GET", "/site-icon/blizzard.png", origin="http://evil.example")
    assert (reply.status, reply.error()) == (403, "origin")
    reply = srv._send(planted, "GET", "/site-icon/blizzard.png", origin="null")
    assert (reply.status, reply.error()) == (403, "origin")
    for host in srv._bad_hosts(port):
        reply = srv._send(planted, "GET", "/site-icon/blizzard.png", host=host)
        assert (reply.status, reply.error()) == (403, "host"), host
    reply = srv._send(planted, "GET", "/site-icon/blizzard.png", origin=f"http://127.0.0.1:{port}")
    assert reply.status == 200


def test_only_reading_an_icon_needs_no_key(planted: Any, recorder: srv.Recorder) -> None:
    for method in ("POST", "PUT", "DELETE", "OPTIONS"):
        reply = srv._send(
            planted, method, "/site-icon/blizzard.png", body=b"{}" if method == "POST" else None
        )
        assert reply.status in (403, 501), method
    reply = srv._send(planted, "POST", srv._target(planted, "/site-icon/blizzard.png"), body=b"{}")
    assert (reply.status, reply.error()) == (405, "method_not_allowed")
    assert recorder.calls() == []


def test_the_command_list_names_each_shipped_icon(planted: Any) -> None:
    reply = srv._send(planted, "GET", srv._target(planted, "/api/commands"))
    assert reply.status == 200
    assert reply.json()["site_icons"] == {
        site: f"/site-icon/{file}" for site, (file, _) in SHIPPED.items()
    }


# ─── the page ────────────────────────────────────────────────────────────────

_ROW = re.compile(r'<nav id="char-links" class="site-row" aria-label="Links">(.*?)</nav>', re.S)


def test_the_buttons_are_one_row_in_two_groups() -> None:
    page = (_TEMPLATES / "page.html").read_text(encoding="utf-8")
    (row,) = _ROW.findall(page)
    profiles, tools = re.findall(
        r'<div id="char-(?:profiles|tools)" class="site-group"[^>]*>(.*?)</div>', row, re.S
    )
    assert re.findall(r'<a id="([^"]+)" class="site-btn"', profiles) == [
        "char-profile-armory",
        "char-profile-raiderio",
        "char-profile-ft",
        "char-profile-journey",
    ]
    assert re.findall(r'<(?:a|button) id="([^"]+)" class="site-btn"', tools) == [
        "char-dressing-link",
        "char-purist-link",
        "char-sim-button",
        "char-talents-link",
    ]
    # Every button: a static element, hidden, with a tooltip naming its site
    # (the dressing room's, See my look's and the talents' are set with
    # their address), its words for a screen reader and its site's src-less
    # icon; no anchor has an href in the markup.
    buttons = re.findall(r"<(?:a|button) [^>]*class=\"site-btn\"[^>]*>.*?</(?:a|button)>", row)
    assert len(buttons) == 8
    for button in buttons:
        assert " hidden>" in button and "href" not in button and "src" not in button, button
        assert re.search(r'<img id="icon-[a-z]+" class="site-icon" alt="" hidden>', button)
        assert re.search(r'<span class="unseen">[^<]+</span>', button)
    # "Your links" is in the Edit links menu; the guild line is in the banner.
    assert '<details id="char-saved" class="char-saved" hidden><summary>Edit links</summary>' in row
    band = page[page.index('<div class="char-band">') : page.index('<div id="art-pick"')]
    assert '<p id="char-guild"' in band and "char-guild-link" in band
    assert page.count('class="site-btn"') == 8


def _every_link() -> dict[str, Any]:
    """`char gear`'s profile links for a character whose region and ruleset
    are known (constructed: the addresses link_sites.toml records)."""
    return char_links._known(
        profiles=[
            _link("armory_character", "blizzard", "Armory", ARMORY),
            _link("journey", "journey", "Journey Companion", JOURNEY),
            _link("raiderio", "raiderio", "Raider.IO", RAIDERIO),
        ]
    )


def test_every_link_shown_before_is_still_its_button_with_the_same_address_constructed(
    server: Any, forever: Path, tmp_path: Path
) -> None:
    scenario, _ = _with(
        server, [{"char_tab": True}, {"links": True}], _every_link(), [char_links._saved_ft(FT)]
    )
    out = _drive(tmp_path / "node", scenario)
    view = _views(out)[-1]
    for key, url in (("armory", ARMORY), ("journey", JOURNEY), ("raiderio", RAIDERIO), ("ft", FT)):
        assert view[key]["hidden"] is False and view[key]["href"] == url, key
    # Each shipped icon is drawn from the server's own path, the others keep
    # their glyph; the page asked for no other picture.
    for site, (file, _) in SHIPPED.items():
        assert view["icons"][site] == {"hidden": False, "src": f"/site-icon/{file}"}, site
    for site in GLYPH_SITES:
        assert view["icons"][site] == {"hidden": True, "src": None}, site
    assert [i for i in out["images"] if "site-icon" in i] == []
    assert sorted(out["site_icons"]) == sorted(f"/site-icon/{file}" for file, _ in SHIPPED.values())
    char_links._only_api(out)


def test_a_missing_address_hides_its_button_constructed(
    server: Any, forever: Path, tmp_path: Path
) -> None:
    made = char_links._known(profiles=[_link("journey", "journey", "Journey Companion", JOURNEY)])
    scenario, _ = _with(server, [{"char_tab": True}, {"links": True}], made, [])
    view = _views(_drive(tmp_path / "node", scenario))[-1]
    assert view["journey"]["hidden"] is False and view["journey"]["href"] == JOURNEY
    for key in ("armory", "raiderio", "ft"):
        assert view[key]["hidden"] is True and view[key]["href"] is None, key
    assert view["rowHidden"] is False


@pytest.mark.parametrize(
    "given",
    [
        {"blizzard": "/site-icon/wowhead.png"},  # another site's icon
        {"blizzard": "/site-icon/blizzard.png?x"},
        {"blizzard": "/site-icon/blizzard.svg"},
        {"blizzard": "/site-icon/../blizzard.png"},
        {"blizzard": "https://worldofwarcraft.blizzard.com/favicon.ico"},
        {"blizzard": "/api/art/" + "0" * 64 + ".png"},
        {"blizzard": 7},
        {"char-guild-link": "/site-icon/char-guild-link.png"},  # not a site key
        {"Blizzard": "/site-icon/Blizzard.png"},
        ["/site-icon/blizzard.png"],
        "/site-icon/blizzard.png",
        None,
    ],
    ids=lambda v: f"constructed: {v!r}",
)
def test_a_hostile_icon_list_draws_no_icon_constructed(
    server: Any, forever: Path, tmp_path: Path, given: Any
) -> None:
    scenario, _ = _with(server, [{"char_tab": True}, {"links": True}], _every_link(), [])
    scenario["commands"]["site_icons"] = given
    out = _drive(tmp_path / "node", scenario)
    view = _views(out)[-1]
    assert all(icon == {"hidden": True, "src": None} for icon in view["icons"].values())
    assert out["site_icons"] == [] and [i for i in out["images"] if "site-icon" in i] == []
    assert view["armory"]["href"] == ARMORY


def test_a_server_with_no_icons_keeps_every_glyph_constructed(
    server: Any, forever: Path, tmp_path: Path
) -> None:
    scenario, _ = _with(server, [{"char_tab": True}, {"links": True}], _every_link(), [])
    del scenario["commands"]["site_icons"]
    view = _views(_drive(tmp_path / "node", scenario))[-1]
    assert all(icon == {"hidden": True, "src": None} for icon in view["icons"].values())
    assert view["armory"]["hidden"] is False
