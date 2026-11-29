"""`links.wowsims_sim`: the address of WoWSims' share link (M22-17).

Graded on the `[[sim.example]]` of the shipped `link_sites.toml`, rebuilt
byte for byte (its hash is `simlink`'s for the recorded export of the
`macos-70888` record; `test_simlink.py` reads it back), and on constructed
values (labelled `constructed`, L8) for the boundaries: a class or spec
word, or a hash, holding anything an address would change, and a damaged
`[sim]` section. Each gives a safe address or no link with a reason,
never a malformed address. The origin is the one the sim's pages name as
canonical; whether WoWSims opens the example is the owner's check
(M21-O2). No network.
"""

from __future__ import annotations

import importlib.resources
import urllib.parse

import pytest

from wowlab_core import links

SITES = links.load_link_sites()
[EXAMPLE] = SITES.sim.example
FOREVER = EXAMPLE.version


def _shipped() -> str:
    return (importlib.resources.files("wowlab_core") / "link_sites.toml").read_text(
        encoding="utf-8"
    )


def test_the_example_is_rebuilt_byte_for_byte() -> None:
    made = links.wowsims_sim(
        EXAMPLE.sim_class,
        EXAMPLE.spec,
        EXAMPLE.hash,
        categories=EXAMPLE.categories,
        version=FOREVER,
    )
    assert isinstance(made, links.Link), made
    assert made.url == EXAMPLE.address
    assert (made.link, made.site, made.site_name, made.label) == (
        "wowsims",
        "wowsims",
        "WoWSims",
        "Open in WoWSims",
    )


def test_the_allowlist_holds_the_sims_origin_exactly() -> None:
    origin = links.origins()["wowsims"]
    assert origin == "https://www.wowsims.com"
    parts = urllib.parse.urlsplit(origin)
    assert parts.scheme == "https" and parts.path == "" and parts.username is None


@pytest.mark.parametrize("categories", ["g", "t", "gt"])
def test_the_address_names_exactly_the_categories_given(categories: str) -> None:
    made = links.wowsims_sim("warlock", "dps", EXAMPLE.hash, categories=categories, version=FOREVER)
    assert isinstance(made, links.Link), made
    assert urllib.parse.urlsplit(made.url).query == f"i={categories}"


@pytest.mark.parametrize(
    "categories",
    ["", None, "tg", "gg", "x", "gtx", "g&x=1", "G", 5],
    ids=lambda v: f"constructed: {v!r}",
)
def test_categories_outside_the_sims_or_out_of_order_get_no_link_constructed(
    categories: object,
) -> None:
    made = links.wowsims_sim(
        "warlock",
        "dps",
        EXAMPLE.hash,
        categories=categories,  # type: ignore[arg-type]
        version=FOREVER,
    )
    assert isinstance(made, links.NoLink), made
    assert made.why == "the settings name no category the sim's page applies"


def test_the_address_round_trips_through_a_url_parser() -> None:
    parts = urllib.parse.urlsplit(EXAMPLE.address)
    assert f"{parts.scheme}://{parts.netloc}" == links.origins()["wowsims"]
    assert parts.path == "/forever/warlock/dps/" and parts.query == "i=gt"
    assert parts.fragment == EXAMPLE.hash
    assert parts.username is None and parts.password is None
    assert urllib.parse.urlunsplit(parts) == EXAMPLE.address


@pytest.mark.parametrize(
    ("sim_class", "spec", "settings"),
    [
        ("warlock/../x", "dps", EXAMPLE.hash),
        ("warlock", "dps?x=1", EXAMPLE.hash),
        ("Warlock", "dps", EXAMPLE.hash),
        ("", "dps", EXAMPLE.hash),
        ("warlock", "", EXAMPLE.hash),
        (None, "dps", EXAMPLE.hash),
        ("warlock", "dps", ""),
        ("warlock", "dps", None),
        ("warlock", "dps", EXAMPLE.hash + "#x"),
        ("warlock", "dps", EXAMPLE.hash + " "),
        ("warlock", "dps", "abc"),  # not whole base64
        ("warlock", "dps", "ab%2F"),
        ("warlock", "dps", "A" * 4100),  # over max_hash
        ("warlock", "dps", "javascript:alert(1)"),
    ],
    ids=lambda v: f"constructed: {str(v)[:24]!r}",
)
def test_a_hostile_value_gets_no_link_constructed(
    sim_class: str | None, spec: str | None, settings: str | None
) -> None:
    made = links.wowsims_sim(sim_class, spec, settings, categories="gt", version=FOREVER)
    assert isinstance(made, links.NoLink), made
    assert made.site == "wowsims" and made.why


def test_a_version_with_no_room_gets_no_link() -> None:
    for version in (None, "11.0.2.56000"):
        made = links.wowsims_sim("warlock", "dps", EXAMPLE.hash, categories="gt", version=version)
        assert isinstance(made, links.NoLink) and "WoWSims" in made.why


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ('origin = "https://www.wowsims.com"', 'origin = "http://www.wowsims.com"'),
        ('origin = "https://www.wowsims.com"', 'origin = "https://user@www.wowsims.com"'),
        ('site = "wowsims"\nlabel', 'site = "nosuch"\nlabel'),
        (
            'rooms = { forever = "/forever/{class}/{spec}/" }',
            'rooms = { forever = "/forever/{class}/" }',
        ),
        (
            'rooms = { forever = "/forever/{class}/{spec}/" }',
            'rooms = { forever = "/forever/{class}/{spec}/{id}" }',
        ),
        (
            'rooms = { forever = "/forever/{class}/{spec}/" }',
            'rooms = { forever = "/f orever/{class}/{spec}/" }',
        ),
        (
            'rooms = { forever = "/forever/{class}/{spec}/" }',
            'rooms = { forever = "/forever/{class}/{spec}/?x" }',
        ),
        ('query = "?i="', 'query = "?i=gt"'),
        ('query = "?i="', 'query = "#i="'),
        ('query = "?i="', 'query = "?i"'),
        ('categories = "gt"\nmax_hash', 'categories = "gg"\nmax_hash'),
        ('categories = "gt"\nmax_hash', 'categories = "g&t"\nmax_hash'),
        ("max_hash = 4096", "max_hash = 0"),
    ],
    ids=lambda v: f"constructed: {v[:40]!r}",
)
def test_a_damaged_sim_section_is_refused_constructed(old: str, new: str) -> None:
    text = _shipped()
    assert text.count(old) == 1
    with pytest.raises(links.LinkSitesError):
        links.parse_link_sites(text.replace(old, new, 1))


def test_a_sim_section_without_an_example_is_refused_constructed() -> None:
    text = _shipped()
    start = text.index("[[sim.example]]")
    end = text.index("# ─── the talent calculator's words")
    with pytest.raises(links.LinkSitesError):
        links.parse_link_sites(text[:start] + text[end:])


def test_build_never_raises_with_an_unusable_file(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken() -> links.LinkSites:
        raise links.LinkSitesError("damaged")

    monkeypatch.setattr(links, "load_link_sites", broken)
    made = links.wowsims_sim("warlock", "dps", EXAMPLE.hash, categories="gt", version=FOREVER)
    assert isinstance(made, links.NoLink) and made.why
