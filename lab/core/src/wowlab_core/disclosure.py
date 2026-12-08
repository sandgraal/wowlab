"""disclosure: "What leaves your machine", said once (M16-07).

`docs/LAB_PLAN.md` §18.1 item 2. The one statement of what wowlab sends over
the network. Its text lives here and nowhere else: `doctor`'s first-run
intro prints `lines()`, and docs/INSTALL.md carries `render_markdown()`
between the `<!-- network:begin -->` and `<!-- network:end -->` markers,
rewritten by `scripts/gen_network_block.py`. A drift test
(`lab/core/tests/test_disclosure.py`) fails when that copy differs.
README.md carries the same markers, but it describes the latest release, so
its copy is rewritten when a release is published
(`scripts/gen_network_block.py --write --readme`), not on every change here.

The words are player copy (`.claude/rules/player-copy.md`): commands in
backticks, which read the same in a terminal and in Markdown, and no ticket,
ADR, module or doc name. Nothing here names a flavor, a product code or a
version (L6).
"""

from __future__ import annotations

__all__ = ["BEGIN", "END", "HEAD", "ROWS", "has_block", "lines", "render_doc", "render_markdown"]

BEGIN = "<!-- network:begin -->"
END = "<!-- network:end -->"

HEAD = (
    "What leaves your machine. Nothing is uploaded: these seven are wowlab's only "
    "network traffic, and no other command makes a request."
)

ROWS: tuple[str, ...] = (
    "`wowlab doctor --check-builds` downloads the public list of game versions from "
    "wago.tools, a community-run public site of game data, and looks for your installed "
    "versions in it; nothing from your install is sent. Without `--check-builds`, "
    "`doctor` makes no network request.",
    "`wowlab db2` and `wowlab looks` download public game data from wago.tools: its list "
    "of game versions, and tables for one version at a time. A table request names that "
    "version: your installed one, or the one you give with `--build`. `wowlab names "
    "fetch` downloads the tables that name races, classes, specs and professions the same "
    "way, for each version you have installed, and only the ones not already downloaded, "
    "with the four tables wowlab finds the art in your game folder through. "
    "`wowlab char model` downloads the tables it needs for your installed version, once, and "
    "`wowlab char twink` the item tables it scores with and the item icon tables, once. "
    "`wowlab talents` downloads the talent tables for the version it reads, your installed "
    "one or the one you give with `--build`, once; `wowlab talents char` only with `--fetch`. "
    "`wowlab lookup --fetch` downloads the item and zone tables (ItemSparse and AreaTable) "
    "for your installed version, only the ones not already downloaded; without `--fetch`, "
    "`wowlab lookup` makes no network request. In `wowlab ui`, the Character tab's "
    "Download the talent tables button, for Open my talents, downloads the talent tables, "
    "the Talents panel's button of the same name the tables `wowlab talents` reads, "
    "the Crew tab's Download the game's map table button downloads the game's map table, "
    "and the Practice tab's Download spell timings button downloads the spell timing "
    "table; `wowlab char sim-export` downloads nothing, and names the talent table it "
    "reads for `wowlab db2 fetch`. Each of these requests sends the table's name and a "
    "build string, the number of the game version the table is for, and names the program "
    "asking: wowlab, its version and its project page.",
    "`wowlab blizzard fetch`, and the page's Fetch from Blizzard buttons (on the character "
    "page and a crew player's Blizzard profile panel), ask Blizzard's own API for one "
    "character's public profile, gear, guild and portrait address, only when you run it or "
    "press it; the Crew tab's Fetch portraits button looks up each player on the page it "
    "shows (a few requests each), and only then. Each asks only with the API client you "
    "created at develop.battle.net "
    "and gave to `wowlab blizzard login`: the request names your region, the game and the "
    "character's names; the client ID and secret go only to Blizzard's sign-in address; "
    "nothing else from your install is sent. Without an API client nothing is asked.",
    "The pictures in `wowlab ui`, item icons on the gear and Twink rows, profession icons "
    "and a portrait on a Crew row or a character's banner, are loaded by your browser from "
    "two sites only: Wowhead's icon site "
    "(wow.zamimg.com) and Blizzard's picture site (render.worldofwarcraft.com). An icon's "
    "request names the icon, the game's own name for it, so that site can tell which item "
    "or profession you are looking at; a portrait's request is the picture's path Blizzard's API gave for "
    "that character, so Blizzard can tell whose portrait you are looking at. A portrait is "
    "shown only for a player whose Blizzard profile you fetched. Like any page, each request "
    "carries your IP address and any cookies your browser keeps for that site. wowlab itself "
    "sends nothing to either site, and without a network the page shows empty boxes.",
    "`wowlab art fill` asks SteamGridDB, a community-run site of game artwork, for pictures "
    "only when the art level is `full` (the default; `wowlab art level` changes it) and you "
    "have kept a SteamGridDB key of your own with `wowlab art key set`; without a key, or at "
    "either of the other two art levels, it asks nothing. In `wowlab ui`, the Character tab runs the "
    "same `art fill` for the character shown when one of its pictures is still a plain "
    "gradient, once per character each time you open the page. Each click on Choose art, and "
    "each click on its More, runs `wowlab art fill --choices` once, which fetches up to 20 "
    "thumbnails of the pictures SteamGridDB lists for the chosen slot, in at most 20 requests "
    "(the next 20 on More). Pinning a SteamGridDB thumbnail to the background, banner or logo "
    "runs the same `art fill` once, for the character shown, to get that picture's full size; "
    "never at start, on a timer or "
    "for a character not on screen. One fill makes at most 12 requests, at most one a second, "
    "and follows no redirect: it looks up World of Warcraft by that name at www.steamgriddb.com "
    "(once; the answer is "
    "kept), asks there for the game's list of pictures of one kind by SteamGridDB's number "
    "for the game (each list is kept for 30 days), and downloads the pictures it chooses from "
    "SteamGridDB's image site (cdn2.steamgriddb.com). The requests to www.steamgriddb.com "
    "send your key, the game's name or number, the kind of picture and which page of its list, "
    "asking only for still pictures in PNG, JPEG or WebP, with adult, joke and flashing pictures left out; a picture's request "
    "sends the picture's address from that list. Every one of these requests also names "
    "the program asking: wowlab and its version. Your key goes to www.steamgriddb.com "
    "only, never to the image site; it is kept in wowlab's settings folder, readable by you "
    "only, and never shown or logged. Like any request, each carries your IP address. "
    "Nothing from your game folder and nothing about your characters is sent. Pictures from "
    "your game folder are read from the game's files on your computer and ask nothing, and "
    "the page loads every art picture from wowlab itself, never from another site.",
    "`wowlab addons updates` asks GitHub's API (api.github.com) for the latest releases of "
    "the addons you name, or of every addon folder with a known GitHub repository with "
    "`--all`, only when you run it, or click it in `wowlab ui`; never at start, on a timer or in the background. One "
    "request per repository, one at a time, at most 30 in a run, and a redirect is followed "
    "only to another GitHub address wowlab lists. Each request names the repository (its "
    "owner and name, which may come from the addon's TOC file or from an addon app's "
    "record) and the program asking, wowlab and its version, and carries your GitHub token "
    "when you kept one with `wowlab addons key set github`; the token goes to "
    "api.github.com only, is kept in wowlab's settings folder, readable by you only, and is "
    "never shown or logged. Like any request, each carries your IP address. Nothing else "
    "from your game folder is sent: no character, account or realm name, and no addon you "
    "did not ask about. `addons updates` downloads and installs nothing. "
    "`wowlab addons install` and `wowlab addons update` ask the same way for the release "
    "list (`addons install` for one repository, or not at all with `--file`; `addons "
    "update` for each addon you name, or every one with `--all`), then download the "
    "release's zip archive from GitHub (github.com, which sends it on from "
    "release-assets.githubusercontent.com; a redirect to any other address is refused), "
    "at most 200 MiB each, only when you run them, or in `wowlab ui` press Show the plan "
    "for a release picked under a row's Update…, or for Update all…. The download carries "
    "no token and names the program asking, wowlab and its version. The archive is kept in "
    "wowlab's data folder, an archive kept already is not downloaded again when GitHub "
    "lists its SHA-256, and your game folder changes only after you confirm the plan.",
    "A link to another site, such as a dressing room or a character's profile, opens in "
    "your own browser, and only when you click it, carrying what that page needs: a "
    "character's name, realm, region and guild, and game ids such as race, body type, "
    "class, level and equipped item and bonus ids. wowlab itself makes no request to it.",
)


def lines(indent: str = "") -> list[str]:
    """The block as terminal lines: the head after `indent`, then one `- `
    line per row, indented two spaces past it."""
    under = " " * len(indent)
    return [indent + HEAD, *(f"{under}  - {row}" for row in ROWS)]


def render_markdown() -> str:
    """The block as Markdown, markers included, ending in a newline."""
    body = [BEGIN, f"**{HEAD}**", "", *(f"- {row}" for row in ROWS), END]
    return "\n".join(body) + "\n"


def has_block(text: str) -> bool:
    """Whether `text` holds exactly one `BEGIN` line and one `END` line
    after it: a document meant to carry the block that has lost it is
    stale, not up to date."""
    return text.count(BEGIN) == 1 and text.count(END) == 1 and text.index(BEGIN) < text.index(END)


def render_doc(text: str) -> str:
    """`text` with every marked block replaced by `render_markdown()`.

    Each `BEGIN` line must be followed by an `END` line; the lines from one
    to the other, both included, are replaced. A document with an unpaired
    marker raises ValueError, so a broken copy is never silently left."""
    out: list[str] = []
    rest = text
    while True:
        start = rest.find(BEGIN)
        if start < 0:
            if END in rest:
                raise ValueError(f"{END} without {BEGIN}")
            out.append(rest)
            return "".join(out)
        stop = rest.find(END, start)
        if stop < 0:
            raise ValueError(f"{BEGIN} without {END}")
        if BEGIN in rest[start + len(BEGIN) : stop]:
            raise ValueError(f"{BEGIN} twice before {END}")
        if END in rest[:start]:
            raise ValueError(f"{END} without {BEGIN}")
        after = stop + len(END)
        if rest[after : after + 1] == "\n":
            after += 1
        out.append(rest[:start])
        out.append(render_markdown())
        rest = rest[after:]
