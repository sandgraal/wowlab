""" "What leaves your machine", said once (M16-07, docs/LAB_PLAN.md §18.1 item 2).

The drift test: docs/INSTALL.md carries the block exactly as
`disclosure.render_markdown()` renders it, between its markers, and
`doctor`'s first-run intro prints `disclosure.lines()`. A copy edited by
hand fails here; `scripts/gen_network_block.py --write` rewrites it.
README.md describes the latest release (M21-01): it keeps its markers, and
its copy is rewritten with `--readme` when a release is published. Reads the
two documents and the package only; nothing is written but into `tmp_path`.
"""

from __future__ import annotations

import ast
import importlib.util
import inspect
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import typer

from wowlab_core import artsgdb, cli, disclosure, firstrun

REPO = Path(__file__).resolve().parents[3]
README = REPO / "README.md"
DOCS = (REPO / "docs" / "INSTALL.md",)


@pytest.mark.parametrize("doc", DOCS, ids=lambda p: p.name)
def test_each_document_carries_the_block_once_and_as_rendered(doc: Path) -> None:
    text = doc.read_text(encoding="utf-8")
    assert text.count(disclosure.BEGIN) == 1 and text.count(disclosure.END) == 1
    assert disclosure.render_markdown() in text, (
        f"{doc.name}: the block differs; run `uv run python scripts/gen_network_block.py --write`"
    )
    assert disclosure.render_doc(text) == text


def test_the_readme_keeps_its_markers_for_the_release() -> None:
    """README.md's copy follows the latest release, not `main`; its markers
    stay so the release's `--write --readme` can put the block back."""
    assert disclosure.has_block(README.read_text(encoding="utf-8"))


def test_the_first_run_intro_prints_the_block() -> None:
    intro = firstrun.intro_lines(store_path=Path("store"))
    block = disclosure.lines(indent="  - ")
    starts = [i for i in range(len(intro)) if intro[i : i + len(block)] == block]
    assert len(starts) == 1, "the intro carries the block once, whole"
    text = "\n".join(intro)
    for row in disclosure.ROWS:
        assert text.count(row) == 1


def test_the_block_has_the_six_rows() -> None:
    doctor, tables, blizzard, art, pictures, link = disclosure.ROWS
    assert doctor.startswith("`wowlab doctor --check-builds` downloads")
    assert "`wowlab db2` and `wowlab looks` download" in tables and "`--build`" in tables
    assert "dressing room" in link and "opens in your own browser, and only when you click" in link
    assert "wowlab itself makes no request to it" in link
    assert "Nothing is uploaded" in disclosure.HEAD and "these six" in disclosure.HEAD
    assert len(disclosure.ROWS) == 6
    # M22-11 (ADR-0040 (2)): the Blizzard profile fetch, what it sends, and
    # that nothing is asked without the player's own API client.
    assert blizzard.startswith("`wowlab blizzard fetch`")
    for said in (
        "only when you run it or press it",
        "develop.battle.net",
        "names your region, the game and the character's names",
        "the client ID and secret go only to Blizzard's sign-in address",
        "nothing else from your install is sent",
        "Without an API client nothing is asked",
    ):
        assert said in blizzard, said
    # M23-13 (ADR-0041, Consequences): SteamGridDB, behind the player's own
    # key, what it is sent and what it never is, and which host gets the key.
    assert art.startswith("wowlab asks SteamGridDB")
    # ADR-0041 (2)'s whole trigger: the command, the page's first showing,
    # the picker; never at start, on a timer, or off screen.
    for said in (
        "when you run `wowlab art fill`",
        "when `wowlab ui` first shows a character whose art is missing",
        "when you open the art picker",
        "never at start, on a timer, or for a character not on screen",
        "only at art level full",
        "only with the key you created in your SteamGridDB preferences",
        "`wowlab art key set`",
        "the requests name the game and the kind of picture",
        "each carries your IP address",
        "the key goes only to SteamGridDB's API (www.steamgriddb.com)",
        "(cdn2.steamgriddb.com) without it",
        "no character name and nothing from your install is sent",
        "Without a key nothing is asked",
        "your browser never asks SteamGridDB",
    ):
        assert said in art, said
    assert "only when you run it" not in art, "the page and the picker ask too"
    # M22-10 (ADR-0040 (1)): the pictures, which hosts the browser asks, and
    # what each request tells that host.
    for said in (
        "loaded by your browser from two sites only",
        "(wow.zamimg.com)",
        "(render.worldofwarcraft.com)",
        "An icon's request names the icon",
        "a portrait's request is the picture's path Blizzard's API gave",
        "only for a player whose Blizzard profile you fetched",
        "each request carries your IP address and any cookies your browser keeps for that site",
        "wowlab itself sends nothing to either site",
    ):
        assert said in pictures, said
    assert "`wowlab char twink`" in tables and "item icon tables" in tables


def test_the_table_row_names_the_downloads_it_used_to_leave_out() -> None:
    """M22-27: `char twink`'s item tables, the talent tables behind the
    talent link and the sim export, the Crew tab's map table and the Practice
    tab's spell timing table, each with what its request sends. The button
    labels are the page's own. The row is player copy, which `doctor`'s
    first-run text prints, so it names each table in plain words, never by
    the game's table name; the library's table names are checked here, so a
    table that is added or renamed is seen."""
    from wowlab_core import gamedata, practice, simexport, talentlink, worldpvp

    tables = disclosure.ROWS[1]
    assert "`wowlab char twink` the item tables it scores with" in tables
    page = (Path(cli.__file__).parent.parent / "ui" / "templates" / "page.html").read_text(
        encoding="utf-8"
    )
    for button in (
        "Download the talent tables",
        "Download the game's map table",
        "Download spell timings",
    ):
        assert f">{button}</button>" in page, button
        assert f"{button} button" in tables, button
    # Each download in plain words, and the table names it stands for, as
    # the library names them today.
    plain = {
        "downloads the talent tables,": (*gamedata.TALENT_TABLES,),
        "names the talent table it reads for `wowlab db2 fetch`": (simexport.TALENT_TABLE,),
        "downloads the game's map table": (worldpvp.MAP_TABLE,),
        "downloads the spell timing table": (practice.TIMING_TABLE,),
    }
    assert talentlink.TABLES == gamedata.TALENT_TABLES
    assert plain["downloads the talent tables,"] == (
        "TraitNode",
        "TraitNodeGroup",
        "TraitNodeGroupXTraitNode",
    )
    assert plain["names the talent table it reads for `wowlab db2 fetch`"] == ("TraitNodeEntry",)
    assert plain["downloads the game's map table"] == ("Map",)
    assert plain["downloads the spell timing table"] == ("SpellCooldowns",)
    for words, names in plain.items():
        assert words in tables, words
        for name in names:
            assert not re.search(rf"\b{name}\b", tables), name
    assert "sends only the table's name and a build string" in tables


def test_the_old_network_sentences_are_gone() -> None:
    """No copy that says `doctor` asks wago.tools unless `--offline`."""
    for doc in (*DOCS, README):
        text = doc.read_text(encoding="utf-8")
        assert "doctor --offline" not in text, doc.name
        assert "`--offline` skips" not in text, doc.name
    intro = "\n".join(firstrun.intro_lines(store_path=Path("store")))
    assert "--offline" not in intro


def _downloaders(source: str) -> set[str]:
    """The top-level functions of a module's source that call
    `_open_gamedata`, directly or through another function of the module."""
    return _callers(source, "_open_gamedata")


def _callers(source: str, target: str) -> set[str]:
    """The top-level functions of a module's source that call `target`,
    directly or through another function of the module."""
    tree = ast.parse(source)
    calls: dict[str, set[str]] = {}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            calls[node.name] = {
                n.func.id
                for n in ast.walk(node)
                if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
            }
    found = {name for name, called in calls.items() if target in called}
    while True:
        more = {name for name, called in calls.items() if called & found} - found
        if not more:
            return found
        found |= more


def _leaves(cmd: Any, path: tuple[str, ...] = ()) -> Iterator[tuple[tuple[str, ...], Any]]:
    subs = getattr(cmd, "commands", None)
    if subs:
        for name, sub in subs.items():
            yield from _leaves(sub, (*path, name))
    else:
        yield path, cmd.callback


def test_every_command_that_downloads_is_named_in_the_block() -> None:
    """M15-11 (security review): every command whose function reaches the
    game-data client (`_open_gamedata`, the only network client, directly or
    through a helper of its own module) is named in one of the rows, by
    itself or by its group (`wowlab db2`, `wowlab looks`). Graded first on
    the commands known to download, so an empty walk fails."""
    text = "\n".join(disclosure.ROWS)
    package = Path(cli.__file__).parent
    by_module = {
        f"wowlab_core.cli.{p.stem}": _downloaders(p.read_text(encoding="utf-8"))
        for p in package.glob("_*.py")
    }
    named: list[str] = []
    for path, callback in _leaves(typer.main.get_command(cli.app)):
        inner = inspect.unwrap(callback)
        if inner.__name__ not in by_module.get(inner.__module__, set()):
            continue
        words = " ".join(path)
        named.append(words)
        assert any(f"`wowlab {' '.join(path[:k])}" in text for k in range(1, len(path) + 1)), (
            f"wowlab {words} downloads game data but the network block does not name it"
        )
    for known in ("char model", "names fetch", "db2 fetch", "doctor"):
        assert known in named, known


def _gen() -> object:
    spec = importlib.util.spec_from_file_location(
        "gen_network_block", REPO / "scripts" / "gen_network_block.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_generator_reports_the_documents_up_to_date(capsys: pytest.CaptureFixture[str]) -> None:
    assert _gen().main(["--check"]) == 0  # type: ignore[attr-defined]
    assert "stale" not in capsys.readouterr().err


def test_a_hand_edited_copy_is_rewritten_constructed() -> None:
    stale = f"before\n{disclosure.BEGIN}\nan old sentence\n{disclosure.END}\nafter\n"
    assert disclosure.render_doc(stale) == f"before\n{disclosure.render_markdown()}after\n"


@pytest.mark.parametrize(
    "text",
    [
        f"{disclosure.BEGIN}\nno end\n",
        f"no begin\n{disclosure.END}\n",
        f"{disclosure.BEGIN}\n{disclosure.BEGIN}\n{disclosure.END}\n",
        f"{disclosure.END}\n{disclosure.BEGIN}\n{disclosure.END}\n",
    ],
    ids=[
        "constructed: begin without end",
        "constructed: end without begin",
        "constructed: begin twice",
        "constructed: end first",
    ],
)
def test_an_unpaired_marker_is_refused(text: str) -> None:
    with pytest.raises(ValueError):
        disclosure.render_doc(text)


@pytest.mark.parametrize("mode", ["--check", "--write"])
def test_the_generator_fails_on_a_document_without_its_markers_constructed(
    tmp_path: Path, mode: str
) -> None:
    doc = tmp_path / "README.md"
    doc.write_text("top\nno block here\n", encoding="utf-8")
    gen = _gen()
    gen.DOCS = (doc,)  # type: ignore[attr-defined]
    assert gen.main([mode]) == 1  # type: ignore[attr-defined]
    assert doc.read_text(encoding="utf-8") == "top\nno block here\n"


def test_the_link_row_says_what_a_link_carries() -> None:
    """M21-01 (ADR-0019, amendment of 2026-11-23): a clicked link may carry
    names, and the row says so; nothing in the block still promises it
    never does."""
    (link,) = [row for row in disclosure.ROWS if "dressing room" in row]
    for carried in ("a character's name, realm, region and guild", "game ids"):
        assert carried in link, carried
    text = disclosure.render_markdown()
    assert "never a name" not in text and "public game ids only" not in text
    for doc in DOCS:
        assert "never a name" not in doc.read_text(encoding="utf-8"), doc.name


def test_the_generator_leaves_the_readme_copy_to_the_release_constructed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    stale = f"top\n{disclosure.BEGIN}\nthe last release's words\n{disclosure.END}\n"
    install = tmp_path / "INSTALL.md"
    install.write_text(f"top\n{disclosure.render_markdown()}", encoding="utf-8")
    readme = tmp_path / "README.md"
    readme.write_text(stale, encoding="utf-8")
    gen = _gen()
    gen.DOCS = (install,)  # type: ignore[attr-defined]
    gen.RELEASE_DOCS = (readme,)  # type: ignore[attr-defined]
    assert gen.main(["--check"]) == 0  # type: ignore[attr-defined]
    assert gen.main(["--write"]) == 0  # type: ignore[attr-defined]
    assert readme.read_text(encoding="utf-8") == stale
    assert gen.main(["--check", "--readme"]) == 1  # type: ignore[attr-defined]
    assert gen.main(["--write", "--readme"]) == 0  # type: ignore[attr-defined]
    assert readme.read_text(encoding="utf-8") == f"top\n{disclosure.render_markdown()}"
    capsys.readouterr()


def test_the_generator_still_fails_on_a_readme_without_its_markers_constructed(
    tmp_path: Path,
) -> None:
    readme = tmp_path / "README.md"
    readme.write_text("top\nno block here\n", encoding="utf-8")
    gen = _gen()
    gen.DOCS = ()  # type: ignore[attr-defined]
    gen.RELEASE_DOCS = (readme,)  # type: ignore[attr-defined]
    assert gen.main(["--check"]) == 1  # type: ignore[attr-defined]
    assert gen.main(["--write"]) == 1  # type: ignore[attr-defined]
    assert readme.read_text(encoding="utf-8") == "top\nno block here\n"


def test_the_art_row_says_the_fill_limits_the_client_keeps() -> None:
    """M23-13: the numbers the art row gives are the client's own, and its
    hosts are the two the client asks."""
    (art,) = [row for row in disclosure.ROWS if "SteamGridDB" in row]
    assert f"at most {artsgdb.MAX_REQUESTS} a fill" in art
    assert artsgdb.LIST_TTL.days == 30 and "asked for again after 30 days" in art
    assert artsgdb.MIN_INTERVAL_S == 1.0 and "one a second" in art
    assert f"({artsgdb.API_HOST})" in art and f"({artsgdb.CDN_HOST})" in art


def test_every_command_that_fills_art_is_named_in_the_block() -> None:
    """M23-13: every command whose function reaches the art fillers
    (`_art_fillers`, which make the SteamGridDB client) is named in the art
    row. Graded first on `art fill`, so an empty walk fails."""
    text = "\n".join(disclosure.ROWS)
    package = Path(cli.__file__).parent
    by_module = {
        f"wowlab_core.cli.{p.stem}": _callers(p.read_text(encoding="utf-8"), "_art_fillers")
        for p in package.glob("_*.py")
    }
    named: list[str] = []
    for path, callback in _leaves(typer.main.get_command(cli.app)):
        inner = inspect.unwrap(callback)
        if inner.__name__ not in by_module.get(inner.__module__, set()):
            continue
        words = " ".join(path)
        named.append(words)
        assert f"`wowlab {words}`" in text, f"wowlab {words} asks SteamGridDB but is not named"
    assert "art fill" in named
