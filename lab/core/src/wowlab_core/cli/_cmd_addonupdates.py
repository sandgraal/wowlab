"""`wowlab addons updates` and `addons key` (M25-24, ADR-0043).

`addons updates` is the one command that asks an addon site anything, and
only about the addons it is given (ADR-0043 (3), (4)): never at start, on a
timer or in the background. `addons key set` asks for a key in a terminal,
hidden, and `wowlab ui` refuses it, as it refuses `art key set`.
"""

import os
from collections.abc import Mapping
from typing import Annotated

import typer

from wowlab_core import addonfetch, addongithub, addonsource, addonupdates
from wowlab_core.cli._common import (
    EXIT_USAGE,
    CliError,
    FlavorOpt,
    JsonOpt,
    NotesOpt,
    RootOpt,
    _emit,
    _handled,
    _home_words,
    _open,
    _Out,
    _plural,
    _say,
    _say_notes,
    _say_prose,
    addons_app,
)

# ─── addons updates ──────────────────────────────────────────────────────────


class AddonsUpdatesReport(_Out):
    """`wowlab addons updates --json`."""

    flavor_folder: str | None  # None when only a repository was named
    source: str  # the site asked: "github"
    key_used: bool  # whether the player's kept token went with the requests
    requests: int  # how many requests were made
    checks: list[addonupdates.Check]
    notes: list[str]


_UPDATES_WHERE = (
    "A folder's repository is the one you named with --repo, else the one an addon app "
    "recorded for it, else a GitHub address in its TOC file. Folders that name the same "
    "repository are asked about once."
)
_UPDATES_COMPARE = (
    "The latest release is the newest one that is not a pre-release. It is compared with the "
    "versions the folders' TOC files give; a version that differs may be newer or older, "
    "which wowlab cannot tell from the names alone."
)
_UPDATES_SENT = (
    "Each request names only the repository asked about, and wowlab and its version; your "
    "GitHub token goes with it when you keep one (`wowlab addons key set github`). Nothing "
    "is downloaded or installed."
)
_UPDATES_NOTES = [_UPDATES_WHERE, _UPDATES_COMPARE, _UPDATES_SENT]
_NOT_SENT: frozenset[str] = frozenset({"no_source", "ambiguous", "not_asked"})

_UPDATE_STATE_WORDS: Mapping[str, str] = {
    "up_to_date": "up to date",
    "differs": "differs from the latest release",
    "unknown": "no version to compare",
    "no_release": "the repository lists no release",
    "not_found": "GitHub has no public repository by that name",
    "rate_limited": "GitHub refused for now (its limit on requests, 60 an hour without a "
    "token); try again later, or keep a token with `wowlab addons key set github`",
    "key_refused": "GitHub refused the kept token; set it again with "
    "`wowlab addons key set github`, or remove it",
    "refused": "refused",
    "unavailable": "could not ask GitHub",
    "not_asked": "not asked",
    "no_source": "no GitHub repository is known for it",
    "ambiguous": "its TOC files name more than one GitHub repository",
}


def _release_words(release: addongithub.GithubRelease) -> str:
    shown = release.name if release.name and release.name != release.tag else None
    words = release.tag + (f' "{shown}"' if shown else "")
    if release.published_at:
        words += f", {release.published_at[:10]}"
    return words


def _check_lines(check: addonupdates.Check) -> list[str]:
    head = ", ".join(check.folders) if check.folders else (check.repo.repo if check.repo else "")
    lines = [head]
    if check.repo is not None:
        where = {
            "player": "named by you",
            "record": f"from {check.repo.directive}'s record",
            "toc": f"from its TOC's {check.repo.directive}",
        }.get(check.repo.found_by, check.repo.found_by)
        lines.append(f"  github.com/{check.repo.repo} ({where})")
    if check.installed:
        lines.append(f"  installed  {', '.join(check.installed)}")
    if check.latest is not None:
        lines.append(f"  latest     {_release_words(check.latest)}")
    if check.newer_prerelease is not None:
        lines.append(f"  newer pre-release  {_release_words(check.newer_prerelease)}")
    words = _UPDATE_STATE_WORDS.get(check.state, check.state)
    if check.state == "unavailable" and check.status is not None:
        words += f" (it answered {check.status})"
    if check.error and check.state in ("refused", "unavailable", "not_asked"):
        words += f": {check.error}"
    if check.state == "no_source" and check.other_source:
        words = f"from {check.other_source}, which wowlab does not ask yet"
    if check.state == "ambiguous":
        words += f" ({', '.join(check.repos_named)}); name one with --repo"
    lines.append(f"  {words}")
    return lines


@addons_app.command(
    "updates", short_help="Ask GitHub for the latest releases of the addons you name."
)
@_handled
def addons_updates(
    folders: Annotated[
        list[str] | None,
        typer.Argument(help="Addon folders under Interface/AddOns/ to ask about."),
    ] = None,
    all_folders: Annotated[
        bool,
        typer.Option("--all", help="Ask about every addon folder with a known repository."),
    ] = False,
    repo: Annotated[
        str | None,
        typer.Option(
            "--repo",
            help="The GitHub repository (owner/repo) to ask, for the one folder named, or "
            "on its own.",
        ),
    ] = None,
    root: RootOpt = None,
    flavor: FlavorOpt = None,
    json_out: JsonOpt = False,
    notes_out: NotesOpt = False,
) -> None:
    """Ask GitHub which releases are available for the addons you name, or
    for every addon folder with --all, and compare the latest with the
    version each folder's TOC gives. Running this command is the only time
    wowlab asks: never at start, on a timer or in the background. One
    request per repository, one at a time, at most 30 in a run. Nothing is
    downloaded or installed, and nothing in the game folder changes.

    \f
    JSON: AddonsUpdatesReport."""
    named = list(folders or [])
    if named and all_folders:
        raise CliError("name addon folders or give --all, not both", EXIT_USAGE)
    if repo is not None and (all_folders or len(named) > 1):
        raise CliError("--repo names the repository of one folder, or stands alone", EXIT_USAGE)
    if not named and not all_folders and repo is None:
        raise CliError(
            "name the addon folders to ask about, give --all, or name a repository with --repo",
            EXIT_USAGE,
        )
    src = addonfetch.source(addongithub.SOURCE_ID)
    try:
        key = addonfetch.read_key(src)
    except addonfetch.AddonKeyError as exc:
        raise CliError(f"{exc}; nothing was asked") from None
    flavor_folder: str | None = None
    if named or all_folders:
        _, chosen, lay = _open(root, flavor)
        flavor_folder = chosen.folder
        addons = list(lay.addons())
        sources = addonsource.match_sources(addons, addonsource.read_managers(), lay.flavor_path)
        planned = addonupdates.plan(addons, sources, named or None, repo)
    else:
        assert repo is not None
        planned = [addonupdates.standalone(repo)]
    checks = addonupdates.ask(planned, addonupdates.github_getter(key))
    report = AddonsUpdatesReport(
        flavor_folder=flavor_folder,
        source=src.id,
        key_used=key is not None,
        requests=sum(1 for c in checks if c.state not in _NOT_SENT),
        checks=checks,
        notes=_UPDATES_NOTES,
    )
    del key
    if json_out:
        _emit(report)
        return
    if not checks:
        _say("No addon folders.")
    for check in checks:
        for line in _check_lines(check):
            _say(line)
    _say()
    token = "with your token" if report.key_used else "without a token"
    _say(f"Asked GitHub {_plural(report.requests, 'time')}, {token}.")
    _say_notes(_UPDATES_NOTES, notes_out)


# ─── addons key ──────────────────────────────────────────────────────────────

addons_key_app = typer.Typer(
    help="Your own keys for the sites wowlab asks about addon updates. Kept in wowlab's "
    "settings folder, readable by you only; asked for in a terminal, never taken as an "
    "option.",
    no_args_is_help=True,
)
addons_app.add_typer(
    addons_key_app,
    name="key",
    short_help="Keep or forget a key for an addon site (terminal only).",
)


class AddonsKeySetReport(_Out):
    """`wowlab addons key set --json`: the key was kept (`saved`) in
    `key_path`. The key itself is never in the report."""

    source: str
    saved: bool
    key_path: str


class AddonsKeyRemoveReport(_Out):
    """`wowlab addons key remove --json`: whether a kept key was removed."""

    source: str
    removed: bool
    key_path: str


AddonSiteArg = Annotated[str, typer.Argument(help="The site: github.")]


def _addons_key_ask(name: str) -> str:
    try:
        value = typer.prompt(name, hide_input=True, err=True)
    except typer.Abort:
        raise CliError("no key was given; nothing was saved") from None
    return str(value).strip()


@addons_key_app.command("set", short_help="Keep your key for an addon site (asked for, hidden).")
@_handled
def addons_key_set(source: AddonSiteArg, json_out: JsonOpt = False) -> None:
    """Keep your own key for an addon site, in a folder of its own
    (addon-keys, in wowlab's settings folder), readable by you only, never in
    the game folder. For GitHub it is a personal access token, which is
    optional: it raises how often GitHub answers, and needs no permissions.
    The key is asked for and not shown as you type it; it is never taken as
    an option, so it stays out of your shell history. It is never printed or
    logged, and goes only to that site's API. Asks the site nothing.

    \f
    JSON: AddonsKeySetReport."""
    src = addonfetch.source(source)
    path = addonfetch.save_key(addonfetch.SourceKey(src, _addons_key_ask(src.key_name)))
    report = AddonsKeySetReport(source=src.id, saved=True, key_path=str(path))
    if json_out:
        _emit(report)
        return
    folder = _home_words(str(path.parent))
    mine = ", readable by you only" if os.name == "posix" else ""
    _say_prose(
        f"Kept your {src.key_name} in {folder}, a folder of its own{mine}. "
        "`wowlab addons updates` uses it.",
        keep=[folder],
    )


@addons_key_app.command("remove", short_help="Forget the kept key for an addon site.")
@_handled
def addons_key_remove(source: AddonSiteArg, json_out: JsonOpt = False) -> None:
    """Remove the kept key for an addon site from wowlab's settings folder.
    Asks the site nothing.

    \f
    JSON: AddonsKeyRemoveReport."""
    src = addonfetch.source(source)
    removed = addonfetch.remove_key(src)
    report = AddonsKeyRemoveReport(
        source=src.id, removed=removed, key_path=str(addonfetch.key_path(src.id))
    )
    if json_out:
        _emit(report)
        return
    _say(f"Removed the kept {src.key_name}." if removed else f"No {src.key_name} is kept.")
