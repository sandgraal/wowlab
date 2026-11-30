"""The twink planner's link goes through the one link builder (M22-28).

"Plan on ForeverTwinking" (M22-06) was formatted in `twink.py` from
`twink.toml`'s origin and path; it is now `link_sites.toml`'s
`twink_planner` template, built by `links.build`, so the address has a
recorded example and the same final check as every outside link, and a
player's own `twink.toml` changes only the class and race words.

Graded on the template's example (rebuilt byte for byte; it is marked
[verify]: the owner's browser history gave the shape, and wowlab never
opens forevertwinking.com, whose terms bar automated agents) and on
constructed hostile words and levels (labelled `constructed`, L8). No
network.
"""

from __future__ import annotations

import ast
import json
import urllib.parse
from pathlib import Path
from typing import Any

import pytest

from wowlab_core import links, twink

FOREVER = "1.60.1.70888"  # a launch client's version (the macos-70888 fixture's)
SITES = links.load_link_sites()
TWINK_SOURCE = Path(twink.__file__)
PLANNER = "https://forevertwinking.com/planner?class=warlock&race=undead&bracket=l29"


def test_the_template_is_the_shipped_files_and_has_an_example() -> None:
    template = SITES.links["twink_planner"]
    assert template.site == "forevertwinking" and template.kind == "planner"
    assert template.label == "Plan on ForeverTwinking"
    examples = [e for e in SITES.example if e.link == "twink_planner"]
    assert [e.address for e in examples] == [PLANNER]
    # Not an owner-given address (M21-O1's two are the profile and build
    # shapes): the example says so.
    assert all("[verify]" in e.recorded for e in examples)


def test_the_example_rebuilds_byte_for_byte() -> None:
    (example,) = [e for e in SITES.example if e.link == "twink_planner"]
    given: dict[str, Any] = dict(example.given)
    made = links.twink_planner(
        given["class_word"], given["race_word"], given["level"], version=given["version"]
    )
    assert isinstance(made, links.Link), made
    assert made.url == example.address
    assert made.label == "Plan on ForeverTwinking" and made.site == "forevertwinking"
    assert made.url.startswith(links.origins()["forevertwinking"] + "/")


def test_the_panel_link_is_the_builders(monkeypatch: pytest.MonkeyPatch) -> None:
    """`twink.planner_link` returns what `links.build` makes, whatever that
    is: a stand-in `Link` comes back as its url, a stand-in `NoLink` as its
    `why` (constructed stand-ins)."""
    config = twink.shipped_config()
    assert twink.planner_link(config, "WARLOCK", 5, 29, version=FOREVER) == (PLANNER, None)
    seen: list[tuple[Any, ...]] = []
    answer: list[links.Link | links.NoLink] = []

    def spy(link: str, **kwargs: Any) -> links.Link | links.NoLink:
        seen.append((link, kwargs.get("version"), kwargs.get("level"), dict(kwargs["names"])))
        return answer[0]

    monkeypatch.setattr(links, "build", spy)
    answer.append(
        links.Link(
            link="twink_planner",
            site="forevertwinking",
            site_name="ForeverTwinking",
            label="Plan on ForeverTwinking",
            url="https://forevertwinking.com/stand-in",
        )
    )
    assert twink.planner_link(config, "MAGE", 8, 19, version=FOREVER) == (
        "https://forevertwinking.com/stand-in",
        None,
    )
    answer[0] = links.NoLink(
        link="twink_planner",
        site="forevertwinking",
        site_name="ForeverTwinking",
        label="Plan on ForeverTwinking",
        why="a stand-in reason",
    )
    assert twink.planner_link(config, "MAGE", 8, 19, version=FOREVER) == (
        None,
        "a stand-in reason",
    )
    called = ("twink_planner", FOREVER, 19, {"class_word": "mage", "race_word": "troll"})
    assert seen == [called, called]


_HOSTILE_WORDS = [
    "war&lock",
    "war=lock",
    "war&race=orc",
    "war#lock",
    "war?x=1",
    "war/lock",
    "warlock/../admin",
    "..",
    ".",
    "war.lock",
    "war%26lock",
    "war%2Flock",
    "war lock",
    " warlock",
    "war'lock",
    'war"lock',
    "<script>",
    "w" + chr(0xE4) + "rlock",  # a letter past ASCII
    "war" + chr(0x202E) + "lock",  # a right-to-left override
    "war" + chr(0x200B) + "lock",  # a zero-width space
    "war\nlock",
    "war\\lock",
    "war4",
    "",
    "w" * 33,
]


@pytest.mark.parametrize("word", _HOSTILE_WORDS, ids=lambda w: f"constructed: {w[:24]!r}")
@pytest.mark.parametrize("which", ["class", "race"])
def test_a_hostile_word_gets_no_link_constructed(which: str, word: str) -> None:
    class_word, race_word = (word, "undead") if which == "class" else ("warlock", word)
    made = links.twink_planner(class_word, race_word, 29, version=FOREVER)
    assert isinstance(made, links.NoLink), made
    assert made.why and "[verify]" not in made.why
    assert f"planner's word for the {which}" in made.why


@pytest.mark.parametrize("word", _HOSTILE_WORDS, ids=lambda w: f"constructed: {w[:24]!r}")
def test_a_hostile_word_in_a_players_config_gets_no_link_constructed(word: str) -> None:
    """`parse_config` refuses each of these words at load, naming the key
    (v0.4.0's check: lowercase ASCII letters, digits and hyphens, 1 to 32),
    except a digit word, which loads (owner ruling, 2026-11-30); and every
    one, loaded or put into the configuration past that check, gets no
    link, because the builder's `planner_word` rule decides."""
    shipped = twink.shipped_config()
    for text in (
        f"[planner.classes]\nWARLOCK = {json.dumps(word)}\n",
        f"[planner.races]\n5 = {json.dumps(word)}\n",
    ):
        if word == "war4":
            loaded = twink.parse_config(text, shipped)
            assert twink.planner_link(loaded, "WARLOCK", 5, 29, version=FOREVER)[0] is None
            continue
        with pytest.raises(twink.TwinkConfigError, match="is not allowed here"):
            twink.parse_config(text, shipped)
    for update in (
        {"classes": {**shipped.planner.classes, "WARLOCK": word}},
        {"races": {**shipped.planner.races, 5: word}},
    ):
        config = shipped.model_copy(update={"planner": shipped.planner.model_copy(update=update)})
        link, why = twink.planner_link(config, "WARLOCK", 5, 29, version=FOREVER)
        assert link is None and why is not None and "planner's word" in why


@pytest.mark.parametrize("level", [0, -1, 1001, 10**12, None, True, "29", 29.0])
def test_a_level_out_of_bounds_gets_no_link_constructed(level: Any) -> None:
    made = links.twink_planner("warlock", "undead", level, version=FOREVER)
    assert isinstance(made, links.NoLink) and made.why == "the level is not one the game has"


@pytest.mark.parametrize("level", [1, 19, 59, 1000])
def test_a_level_in_bounds_is_written_as_it_is(level: int) -> None:
    made = links.twink_planner("warlock", "undead", level, version=FOREVER)
    assert isinstance(made, links.Link) and made.url.endswith(f"&bracket=l{level}")


def test_a_hyphenated_word_is_kept() -> None:
    made = links.twink_planner("warlock", "night-elf", 29, version=FOREVER)
    assert isinstance(made, links.Link)
    assert made.url.endswith("?class=warlock&race=night-elf&bracket=l29")


def test_a_client_with_no_room_gets_no_link() -> None:
    for version in (None, "11.0.2.56000"):
        made = links.twink_planner("warlock", "undead", 29, version=version)
        assert isinstance(made, links.NoLink) and made.why
        assert (
            twink.planner_link(twink.shipped_config(), "WARLOCK", 5, 29, version=version)[0] is None
        )


def test_every_built_address_is_one_query_of_three_pairs() -> None:
    config = twink.shipped_config()
    for klass in config.planner.classes:
        for race in config.planner.races:
            for bracket in config.brackets:
                url, why = twink.planner_link(config, klass, race, bracket, version=FOREVER)
                assert url is not None and why is None
                parts = urllib.parse.urlsplit(url)
                assert f"{parts.scheme}://{parts.netloc}" == links.origins()["forevertwinking"]
                assert parts.path == "/planner" and parts.fragment == ""
                query = urllib.parse.parse_qsl(parts.query, strict_parsing=True)
                assert [k for k, _ in query] == ["class", "race", "bracket"]
                assert query[2][1] == f"l{bracket}"


@pytest.mark.parametrize(
    ("text", "ignored"),
    [
        ('[planner]\norigin = "https://evil.example"\n', ["[planner] origin"]),
        ('[planner]\npath = "/../x"\n', ["[planner] path"]),
        (
            '[planner]\norigin = "https://evil.example"\npath = "/x"\n',
            ["[planner] origin", "[planner] path"],
        ),
        ('[planner]\norigin = 7\npath = ["x"]\n', ["[planner] origin", "[planner] path"]),
    ],
    ids=lambda v: f"constructed: {str(v)[:40]!r}",
)
def test_a_players_twink_toml_cannot_set_the_address_constructed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, text: str, ignored: list[str]
) -> None:
    """Owner ruling, 2026-11-30: `[planner] origin` and `path` (as v0.4.0's
    shipped file had them) are read and ignored, with one note, not refused;
    whatever they hold, the address is the builder's."""
    shipped = twink.shipped_config()
    assert twink.parse_config(text, shipped) == shipped
    mine = tmp_path / "config" / twink.CONFIG_FILE
    mine.parent.mkdir()
    mine.write_text(text, encoding="utf-8")
    monkeypatch.setattr(twink, "user_config_path", lambda: mine)
    source = twink.load_config()
    assert source.source == "user" and source.ignored == ignored
    assert twink.planner_link(source.config, "WARLOCK", 5, 29, version=FOREVER) == (PLANNER, None)
    assert not {"origin", "path"} & set(twink.Planner.model_fields)


def test_a_file_without_the_old_keys_ignores_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mine = tmp_path / "config" / twink.CONFIG_FILE
    mine.parent.mkdir()
    mine.write_text('[planner.races]\n5 = "forsaken"\n', encoding="utf-8")
    monkeypatch.setattr(twink, "user_config_path", lambda: mine)
    assert twink.load_config().ignored == []
    monkeypatch.setattr(twink, "user_config_path", lambda: tmp_path / "none" / "twink.toml")
    assert twink.load_config().ignored == []


def _strings(tree: ast.AST) -> list[str]:
    out: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            out.append(node.value)
    return out


def test_twink_holds_no_url_format_string() -> None:
    """`twink.py` formats no address: no scheme, host, path or query text
    of the planner in any string or f-string part, and no `urllib`."""
    tree = ast.parse(TWINK_SOURCE.read_text(encoding="utf-8"))
    for text in _strings(tree):
        lowered = text.lower()
        for piece in ("://", "forevertwinking.com", "/planner", "?class", "&race", "bracket=l"):
            assert piece not in lowered, (piece, text[:80])
    imported = {
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
    } | {node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
    assert not any(name and name.split(".")[0] == "urllib" for name in imported)
    assert "PLANNER_SITE" not in twink.__all__
