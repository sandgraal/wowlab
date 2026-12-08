"""`wowlab addons install`, `addons update` and `addons pin` (M25-25, ADR-0043 (5), (6)).

`addons install` puts one addon's release archive into `Interface/AddOns/`:
from GitHub (the folder's repository, as `addons updates` finds it, or
`--repo`), or from an archive file the player downloaded (`--file`, the
command line only). `addons update` does the same for every addon asked
about whose latest release differs from the installed version, skipping
pinned ones and ones changed since wowlab installed them, each with a note.
Both show the plan (the version change, the folders added, updated and
removed, and every file added, replaced or deleted), ask, and write through one guard transaction;
`wowlab undo` reverses it.

A fetch happens only when one of them runs (ADR-0043 (3)): the release list
(one request per repository) and the archive, which is kept in wowlab's
data folder by its SHA-256 (`addonarchive`). `--expect` pins the plan: for
`addons install` the archive's SHA-256 and the plan's, and a confirmed run
whose archive is kept already asks GitHub nothing; for `addons update` the
plan's, and the confirmed run asks for the release lists again (an archive
GitHub lists with a SHA-256 kept already is not downloaded again).

`addons pin` keeps a folder's version so `addons update` skips it; it writes
only wowlab's own data folder.
"""

import os
import re
import stat
from collections.abc import Sequence
from pathlib import Path
from typing import Annotated

import typer

from wowlab_core import (
    addonarchive,
    addonfetch,
    addongithub,
    addonmanager,
    addonsource,
    addonupdates,
    install,
    layout,
    snapshot,
)
from wowlab_core.cli._common import (
    EXIT_REFUSED,
    EXIT_USAGE,
    CliError,
    FlavorOpt,
    JsonOpt,
    RootOpt,
    YesOpt,
    _bytes,
    _confirm,
    _emit,
    _handled,
    _open,
    _Out,
    _plural,
    _say,
    _say_err,
    addons_app,
)

_SHA = "[0-9a-f]{64}"


class AddonsSkipped(_Out):
    """One addon `addons update` leaves alone, and why."""

    folders: list[str]
    repo: str | None
    reason: str


class AddonsInstallReport(_Out):
    """`wowlab addons install --json` and `addons update --json`: the plan,
    and whether it was written."""

    flavor_folder: str
    sources: list[addonmanager.SourcePlan]
    changes: list[addonmanager.FileChange]
    skipped: list[AddonsSkipped]  # `addons update` only
    requests: int  # requests to GitHub's API this run made
    downloads: int  # archives this run downloaded (0 when kept already)
    # The one archive `addons install` installs; None for `addons update`.
    archive_sha256: str | None
    plan_sha256: str  # the archives and every change; what `--expect` pins
    written: bool
    transaction: str | None  # the journal record (`wowlab undo` reverses it)
    notes: list[str]


class AddonsPinReport(_Out):
    """`wowlab addons pin --json`: the pins of the game version, after the
    change, and what changed."""

    flavor_folder: str
    folder: str | None
    pinned: bool | None  # the folder's state after the run; None when none was named
    changed: bool
    pins: list[addonmanager.Pin]


_UNDO_NOTE = (
    "SavedVariables are not touched. `wowlab undo` puts the old files back and deletes the "
    "ones this added. If you have played since, the addon may have rewritten its settings in "
    "WTF for the new version; undo does not put those back."
)
_UNTRACKED_NOTE = (
    "wowlab has no record of installing this folder (by hand or another app), so it cannot "
    "tell whether you changed any file; files not in the release are deleted."
)
_SUFFIXED_NOTE = (
    "A folder with only suffixed TOC files (Name_Suffix.toc or Name-Suffix.toc) loads only on "
    "the game types those suffixes name."
)
_DIFFERS_NOTE = "installed version differs; wowlab does not compare versions"
_NO_RECORDS_NOTE = (
    "wowlab keeps no record of installing any addon in this game version yet, so --all "
    "updates nothing it did not install; name an addon to update it."
)
_ARCHIVE_NOTE = (
    "Only top-level folders with a TOC file named after them are installed; nothing in the "
    "archive is run. The archive is kept in wowlab's data folder, never in the game folder."
)
_LOCAL_NOTE = (
    "A file marked 'changed since wowlab installed it' does not hold what wowlab put there "
    "(an edit, a patch or another app); the update replaces it."
)

# ─── where an archive comes from ─────────────────────────────────────────────


def _expect_two(expect: str | None) -> tuple[str | None, str | None]:
    if expect is None:
        return None, None
    archive, sep, made = expect.partition(":")
    if not sep or not re.fullmatch(_SHA, archive) or not re.fullmatch(_SHA, made):
        raise CliError(
            f"--expect {expect!r} is not ARCHIVE:PLAN, the two lowercase SHA-256s "
            "archive_sha256 and plan_sha256 of an earlier run's --json",
            EXIT_USAGE,
        )
    return archive, made


def _expect_one(expect: str | None) -> str | None:
    if expect is not None and not re.fullmatch(_SHA, expect):
        raise CliError(
            f"--expect {expect!r} is not PLAN, the lowercase SHA-256 plan_sha256 of an earlier "
            "run's --json",
            EXIT_USAGE,
        )
    return expect


def _read_file(path: Path) -> bytes:
    """An archive file the player named, read without following a link."""
    try:
        fd = os.open(
            path,
            os.O_RDONLY
            | getattr(os, "O_NOFOLLOW", 0)
            | getattr(os, "O_BINARY", 0)
            | getattr(os, "O_NONBLOCK", 0),
        )
    except OSError as exc:
        raise CliError(f"{path} could not be opened ({exc.strerror or exc})") from None
    with os.fdopen(fd, "rb") as handle:
        if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
            raise CliError(f"{path} is not a plain file")
        data = handle.read(addonarchive.MAX_DOWNLOAD_BYTES + 1)
    if len(data) > addonarchive.MAX_DOWNLOAD_BYTES:
        raise CliError(
            f"{path} is over wowlab's limit of {addonarchive.MAX_DOWNLOAD_BYTES:,} bytes for "
            "an archive",
            EXIT_REFUSED,
        )
    return data


def _pick_release(
    releases: Sequence[addongithub.GithubRelease], tag: str | None, repo: str
) -> addongithub.GithubRelease:
    if tag is not None:
        for release in releases:
            if release.tag == tag:
                return release
        raise CliError(
            f"github.com/{repo} lists no release {tag!r} among its latest "
            f"{addongithub.RELEASES_PER_PAGE}; nothing was downloaded"
        )
    for release in releases:
        if not release.prerelease:
            return release
    raise CliError(f"github.com/{repo} lists no release; nothing was downloaded")


def _zip_assets(release: addongithub.GithubRelease) -> list[addongithub.GithubAsset]:
    return [a for a in release.assets if a.name.casefold().endswith(".zip") and a.download_url]


def _pick_asset(release: addongithub.GithubRelease, asset: str | None) -> addongithub.GithubAsset:
    zips = _zip_assets(release)
    if asset is not None:
        found = [a for a in release.assets if a.name == asset]
        if not found:
            raise CliError(
                f"release {release.tag} has no file {asset!r}; it has: "
                + (", ".join(a.name for a in release.assets) or "none")
            )
        if found[0] not in zips:
            raise CliError(
                f"{asset!r} is not a zip archive wowlab can fetch from GitHub's listed hosts"
            )
        return found[0]
    if len(zips) == 1:
        return zips[0]
    if not zips:
        raise CliError(
            f"release {release.tag} has no zip archive to install (GitHub's own source-code "
            "archives are not addon packages); nothing was downloaded"
        )
    raise CliError(
        f"release {release.tag} has {len(zips)} zip archives; name one with --asset: "
        + ", ".join(a.name for a in zips),
        EXIT_USAGE,
    )


class _Fetch:
    """What one run asked and downloaded."""

    def __init__(self) -> None:
        self.requests = 0
        self.downloads = 0
        self._get: addonupdates.Getter | None = None
        self._down: addonarchive.Downloader | None = None

    def getter(self) -> addonupdates.Getter:
        if self._get is None:
            src = addonfetch.source(addongithub.SOURCE_ID)
            try:
                key = addonfetch.read_key(src)
            except addonfetch.AddonKeyError as exc:
                raise CliError(f"{exc}; nothing was asked") from None
            inner = addonupdates.github_getter(key)

            def counted(url: str) -> addonfetch.SourceReply:
                self.requests += 1
                return inner(url)

            self._get = counted
        return self._get

    def releases(self, repo: str) -> tuple[addongithub.GithubRelease, ...]:
        reply = self.getter()(addongithub.releases_url(repo))
        if reply.status == 404:
            raise CliError(f"GitHub has no public repository github.com/{repo}")
        if reply.status in (403, 429):
            raise CliError(
                "GitHub refused for now (its limit on requests, 60 an hour without a token); try "
                "again later, or keep a token with `wowlab addons key set github`"
            )
        if reply.status != 200:
            raise CliError(f"GitHub answered {reply.status} for github.com/{repo}")
        return addongithub.parse_releases(reply.data)

    def archive(self, asset: addongithub.GithubAsset) -> bytes:
        if asset.sha256 is not None and addonarchive.has_archive(asset.sha256):
            return addonarchive.read_archive(asset.sha256)
        if self._down is None:
            self._down = addonarchive.source_downloader(addonfetch.source(addongithub.SOURCE_ID))
        assert asset.download_url is not None
        data = addonarchive.download(
            asset.download_url, self._down, size=asset.size, sha256=asset.sha256
        )
        self.downloads += 1
        addonarchive.keep_archive(data)
        return data


# ─── the plan, in words ──────────────────────────────────────────────────────


def _archive_source_words(sp: addonmanager.SourcePlan) -> str:
    s = sp.source
    if s.repo is not None:
        where = f"github.com/{s.repo}" + (f", release {s.tag}" if s.tag else "")
        if s.asset:
            where += f" ({s.asset})"
    else:
        where = f"the file {s.file}"
    return (
        f"From {where}: {_bytes(sp.archive_bytes)}, {_plural(sp.files, 'file')} "
        f"({_bytes(sp.unpacked_bytes)} unpacked)"
    )


_CHANGE_WORDS = {
    "add": "add",
    "update": "update",
    "remove": "remove",
    "unchanged": "unchanged",
    "kept": "kept",
}
_UNDER = " " * 12


def _plan_lines(report: AddonsInstallReport, *, update: bool = False) -> list[str]:
    lines: list[str] = []
    for sp in report.sources:
        lines.append(_archive_source_words(sp) + ":")
        for f in sp.folders:
            was = f.installed_version or "no version"
            now = f.new_version or "no version"
            words = f"  {_CHANGE_WORDS[f.change]:<9} {f.folder}"
            if f.pinned:
                words += " (pinned)"
            if f.change == "remove":
                words += (
                    f" (its files; the empty folder stays, and the game lists no addon from a "
                    f"folder without a TOC)  ({was}; no longer in the release)"
                )
            elif f.change == "kept":
                verb = "requires" if len(f.needed_by) == 1 else "require"
                words += (
                    f"  ({was}, from the earlier release, left in place because "
                    f"{', '.join(f.needed_by)} {verb} it; the new release no longer ships it "
                    "and may not work with it)"
                )
            elif f.change == "add":
                words += f"  (new, {now})"
            else:
                words += f"  {was} -> {now}"
                if update and f.change == "update":
                    words += f" ({_DIFFERS_NOTE})"
            if f.change not in ("remove", "kept"):
                words += (
                    f"  [{f.added} added, {f.replaced} replaced, {f.deleted} deleted, "
                    f"{f.unchanged} unchanged]"
                )
            lines.append(words)
            if f.tocs:
                lines.append(f"{_UNDER}TOC files: {', '.join(f.tocs)}")
            if f.optional_for:
                lines.append(
                    f"{_UNDER}named as optional by {', '.join(f.optional_for)}, which load "
                    "without it"
                )
            if not f.tracked and f.change in ("update", "remove"):
                lines.append(_UNDER + _UNTRACKED_NOTE)
            if f.changed_locally:
                lines.append(
                    f"{_UNDER}changed since wowlab installed it: "
                    f"{_plural(len(f.changed_locally), 'file')}"
                )
        for d in sp.dropped:
            lines.append(f"  not installed  {d.name}: {d.reason}")
    for skip in report.skipped:
        who = ", ".join(skip.folders) or (skip.repo or "")
        lines.append(f"Skipped {who}: {skip.reason}")
    if report.changes:
        lines.append("Files:")
    for c in report.changes:
        size = f"  ({_bytes(c.size)})" if c.size is not None else ""
        local = "  (changed since wowlab installed it)" if c.changed_locally else ""
        lines.append(f"  {c.change:<8} {c.path}{size}{local}")
    return lines


def _finish(
    report: AddonsInstallReport,
    *,
    made: addonmanager.InstallPlan,
    chosen: install.Flavor,
    archives: Sequence[tuple[addonmanager.Source, bytes]],
    store: snapshot.SnapshotStore,
    expect_archive: str | None,
    expect_plan: str | None,
    yes: bool,
    json_out: bool,
    update: bool = False,
) -> None:
    def refuse(words: str) -> None:
        if json_out:
            _emit(report)
        raise CliError(words, EXIT_REFUSED)

    if expect_archive is not None and report.archive_sha256 != expect_archive:
        refuse(
            f"the archive has SHA-256 {report.archive_sha256}, not the expected "
            f"{expect_archive}, so nothing was written; run the command again to see the new plan"
        )
    if expect_plan is not None and report.plan_sha256 != expect_plan:
        refuse(
            f"the plan is now {report.plan_sha256}, not the expected {expect_plan}: something "
            "changed after it was made, so nothing was written; run the command again to see "
            "the new plan"
        )
    if not report.changes:
        if json_out:
            _emit(report)
            return
        for line in _plan_lines(report, update=update):
            _say(line)
        _say("Nothing to change.")
        return
    show = _say if not json_out else _say_err
    if not yes:
        for line in _plan_lines(report, update=update):
            show(line)
        for note in report.notes:
            show(note)
    try:
        _confirm("Make these changes?", yes)
    except typer.Exit:
        if json_out:
            _emit(report)
        raise
    record = addonmanager.apply(made, chosen, archives, store=store.path)
    done = report.model_copy(update={"written": True, "transaction": record})
    if json_out:
        _emit(done)
        return
    folders = [f for sp in report.sources for f in sp.folders]
    put = [f.folder for f in folders if f.change in ("add", "update")]
    gone = [f.folder for f in folders if f.change == "remove"]
    said = f"Installed {', '.join(put) or 'nothing new'}"
    if gone:
        said += f"; removed the files of {', '.join(gone)}"
    _say(
        said + ". The change takes effect the next time you start the game. `wowlab undo` puts "
        "the old files back (SavedVariables were not touched)."
    )


def _report(
    chosen: install.Flavor,
    made: addonmanager.InstallPlan,
    fetch: _Fetch,
    *,
    archive: str | None,
    skipped: Sequence[AddonsSkipped] = (),
) -> AddonsInstallReport:
    notes = [_ARCHIVE_NOTE, _UNDO_NOTE]
    folders = [f for sp in made.sources for f in sp.folders]
    if any(f.tocs and all(_suffixed(f.folder, n) for n in f.tocs) for f in folders):
        notes.insert(0, _SUFFIXED_NOTE)
    if any(c.changed_locally for c in made.changes):
        notes.insert(0, _LOCAL_NOTE)
    return AddonsInstallReport(
        flavor_folder=chosen.folder,
        sources=list(made.sources),
        changes=list(made.changes),
        skipped=list(skipped),
        requests=fetch.requests,
        downloads=fetch.downloads,
        archive_sha256=archive,
        plan_sha256=made.plan_sha256,
        written=False,
        transaction=None,
        notes=notes,
    )


def _suffixed(folder: str, toc: str) -> bool:
    """Whether `toc` is `<folder>_<Suffix>.toc` or `<folder>-<Suffix>.toc`."""
    return toc[: -len(".toc")].casefold() != folder.casefold()


def _folder_repo(
    addons: Sequence[layout.Addon], sources: addonsource.AddonSources | None, folder: str
) -> addongithub.RepoFound:
    planned = addonupdates.plan(addons, sources, [folder])
    item = planned[0]
    if item.repo is None:
        if len(item.repos_named) > 1:
            raise CliError(
                f"{folder}'s TOC files name more than one GitHub repository "
                f"({', '.join(item.repos_named)}); name one with --repo",
                EXIT_USAGE,
            )
        other = f" (it comes from {item.other_source}, which wowlab does not fetch from yet)"
        raise CliError(
            f"no GitHub repository is known for {folder}"
            + (other if item.other_source else "")
            + "; name one with --repo, or install an archive you downloaded with --file",
            EXIT_USAGE,
        )
    return item.repo


ExpectTwoOpt = Annotated[
    str | None,
    typer.Option(
        "--expect",
        metavar="ARCHIVE:PLAN",
        help="Install only if the archive still has the SHA-256 ARCHIVE and the plan the "
        "SHA-256 PLAN (archive_sha256 and plan_sha256 in an earlier run's --json): else "
        "refused, exit 3, nothing written. A kept archive of that SHA-256 is used without "
        "asking GitHub. For a plan shown by one run and confirmed by another.",
    ),
]
ExpectPlanOpt = Annotated[
    str | None,
    typer.Option(
        "--expect",
        metavar="PLAN",
        help="Update only if the plan still has the SHA-256 PLAN (plan_sha256 in an earlier "
        "run's --json): else refused, exit 3, nothing written. For a plan shown by one run "
        "and confirmed by another.",
    ),
]


@addons_app.command(
    "install", short_help="Install or update one addon from its release archive (asks first)."
)
@_handled
def addons_install(
    addon: Annotated[
        str | None,
        typer.Argument(
            help="The addon folder under Interface/AddOns/ to update; its GitHub repository is "
            "found as `addons updates` finds it."
        ),
    ] = None,
    repo: Annotated[
        str | None,
        typer.Option("--repo", help="The GitHub repository (owner/repo) to install from."),
    ] = None,
    tag: Annotated[
        str | None,
        typer.Option("--tag", help="The release to install, by its tag; else the latest."),
    ] = None,
    asset: Annotated[
        str | None,
        typer.Option(
            "--asset", help="The release's zip file to install, when it has more than one."
        ),
    ] = None,
    file: Annotated[
        Path | None,
        typer.Option(
            "--file",
            help="Install a zip archive you downloaded yourself, instead of asking GitHub.",
            dir_okay=False,
        ),
    ] = None,
    expect: ExpectTwoOpt = None,
    yes: YesOpt = False,
    root: RootOpt = None,
    flavor: FlavorOpt = None,
    json_out: JsonOpt = False,
) -> None:
    """Install an addon, or another version of one, from its release
    archive: the latest release of the folder's GitHub repository (or
    --repo's, or the release --tag names), or a zip file you downloaded
    (--file). Only top-level folders with a TOC file named after them are
    installed; an archive with absolute paths, '..', links, devices or names
    that differ only in case is refused whole, and so is one over 200 MiB,
    or over 2 GiB or 50,000 files unpacked. Nothing in it is run.

    Shows the plan first: the version change, the folders added, updated
    and removed, and every file added, replaced or deleted, naming any file
    changed since wowlab installed it. Then asks, and writes through the
    write gate in one change: the game must be closed, a snapshot is taken
    first, and `wowlab undo` puts the old files back. SavedVariables are
    never touched. Asks GitHub only when you run it (one request for the
    release list, then the archive), and keeps the archive in wowlab's data
    folder.

    \f
    JSON: AddonsInstallReport."""
    expect_archive, expect_plan = _expect_two(expect)
    if file is not None and (repo or tag or asset):
        raise CliError(
            "--file installs that archive; --repo, --tag and --asset ask GitHub", EXIT_USAGE
        )
    if file is None and addon is None and repo is None:
        raise CliError(
            "name the addon folder to update, a repository with --repo, or an archive with --file",
            EXIT_USAGE,
        )
    store = snapshot.SnapshotStore()
    _, chosen, lay = _open(root, flavor)
    fetch = _Fetch()
    if file is not None:
        data = _read_file(file)
        source = addonmanager.Source(file=str(file))
    else:
        if repo is not None:
            named = addongithub.parse_repo(repo)
            if named is None:
                raise CliError(f"{repo!r} is not a GitHub repository (owner/repo)", EXIT_USAGE)
        else:
            assert addon is not None
            addons = list(lay.addons())
            found = addonsource.match_sources(addons, addonsource.read_managers(), lay.flavor_path)
            named = _folder_repo(addons, found, addon).repo
        if expect_archive is not None and addonarchive.has_archive(expect_archive):
            data = addonarchive.read_archive(expect_archive)
            source = addonmanager.Source(repo=named, tag=tag, asset=asset)
        else:
            release = _pick_release(fetch.releases(named), tag, named)
            chosen_asset = _pick_asset(release, asset)
            data = fetch.archive(chosen_asset)
            source = addonmanager.Source(
                repo=named, tag=release.tag, asset=chosen_asset.name, url=chosen_asset.download_url
            )
    archives = [(source, data)]
    made = addonmanager.plan(chosen, archives, store=store.path)
    report = _report(chosen, made, fetch, archive=made.sources[0].archive_sha256)
    _finish(
        report,
        made=made,
        chosen=chosen,
        archives=archives,
        store=store,
        expect_archive=expect_archive,
        expect_plan=expect_plan,
        yes=yes,
        json_out=json_out,
    )


# ─── addons update ───────────────────────────────────────────────────────────


def _skip_words(check: addonupdates.Check) -> str | None:
    """Why `addons update` leaves a checked addon alone, or None."""
    if check.state == "differs":
        return None
    words = {
        "up_to_date": "up to date",
        "unknown": "its TOC files give no version to compare; install a release of it with "
        "`wowlab addons install`",
        "no_release": "its repository lists no release",
        "not_found": "GitHub has no public repository by that name",
        "rate_limited": "GitHub refused for now (its limit on requests); try again later",
        "key_refused": "GitHub refused the kept token",
        "not_asked": "not asked: " + (check.error or "the run stopped first"),
        "no_source": "no GitHub repository is known for it",
        "ambiguous": "its TOC files name more than one GitHub repository",
    }.get(check.state)
    if check.state == "no_source" and check.other_source:
        words = f"from {check.other_source}, which wowlab does not fetch from yet"
    return words or f"{check.state}: {check.error or 'could not ask GitHub'}"


def _pinned_words(folder: str, version: str | None) -> str:
    return (
        f"{folder} is pinned at {version or 'its version'}; "
        f"`wowlab addons pin {folder} --off` lets Update all update it"
    )


def _local_words(folder: str, count: int) -> str:
    return (
        f"{folder} changed since wowlab installed it ({_plural(count, 'file')}); update it "
        f"on its own with `wowlab addons install {folder}` to see what is replaced"
    )


def _untracked_words(folder: str) -> str:
    return (
        f"wowlab has no record of installing {folder} (by hand or another app), so it cannot "
        f"tell whether you changed it; name it (`wowlab addons update {folder}`) to update it"
    )


def _held_back(sp: addonmanager.SourcePlan, named: set[str]) -> str | None:
    """Why a planned source is left out of an update: a folder it would
    change or remove is pinned, changed since wowlab installed it, or not
    installed by wowlab and not named by the player. None: it goes ahead."""
    for f in sp.folders:
        if f.change not in ("update", "remove"):
            continue  # added, unchanged or kept: nothing there is replaced or deleted
        if f.pinned:
            return _pinned_words(f.folder, f.installed_version)
        if f.changed_locally:
            return _local_words(f.folder, len(f.changed_locally))
        if not f.tracked and f.folder.casefold() not in named:
            return _untracked_words(f.folder)
    return None


@addons_app.command(
    "update",
    short_help="Update the addons whose latest GitHub release differs from the installed "
    "version (asks first).",
)
@_handled
def addons_update(
    folders: Annotated[
        list[str] | None,
        typer.Argument(help="Addon folders under Interface/AddOns/ to update."),
    ] = None,
    all_folders: Annotated[
        bool,
        typer.Option("--all", help="Update every addon folder with a known GitHub repository."),
    ] = False,
    expect: ExpectPlanOpt = None,
    yes: YesOpt = False,
    root: RootOpt = None,
    flavor: FlavorOpt = None,
    json_out: JsonOpt = False,
) -> None:
    """Update the addons you name, or all of them with --all, to their
    latest GitHub release: asks GitHub as `addons updates` does, and installs
    each latest release whose version differs from the installed one (it
    differs, which may be older or newer: wowlab does not compare versions).
    A release is left alone, with a note, when any folder it would change or
    remove is pinned (`wowlab addons pin`), was changed since wowlab
    installed it, or was installed by hand or by another app (wowlab has no
    record of it) and you did not name it: --all updates only what wowlab
    installed. A release already up to date, or with more than one zip
    file, is left alone too.

    Shows the plan first, then asks, and writes every update through the
    write gate in one change: the game must be closed, a snapshot is taken
    first, and `wowlab undo` puts every old file back. SavedVariables are
    never touched. Asks GitHub only when you run it.

    \f
    JSON: AddonsInstallReport."""
    expect_plan = _expect_one(expect)
    named = list(folders or [])
    if named and all_folders:
        raise CliError("name addon folders or give --all, not both", EXIT_USAGE)
    if not named and not all_folders:
        raise CliError("name the addon folders to update, or give --all", EXIT_USAGE)
    store = snapshot.SnapshotStore()
    _, chosen, lay = _open(root, flavor)
    addons = list(lay.addons())
    sources = addonsource.match_sources(addons, addonsource.read_managers(), lay.flavor_path)
    planned = addonupdates.plan(addons, sources, named or None)
    fetch = _Fetch()
    checks = addonupdates.ask(planned, fetch.getter())
    skipped: list[AddonsSkipped] = []
    archives: list[tuple[addonmanager.Source, bytes]] = []
    wanted = {n.casefold() for n in named}
    for check in checks:
        repo = check.repo.repo if check.repo is not None else None
        why = _skip_words(check)
        if why is None:
            for folder in check.folders:
                record, pinned, local = addonmanager.folder_state(chosen, folder, store=store.path)
                if pinned is not None:
                    why = _pinned_words(folder, pinned.version)
                    break
                if local:
                    why = _local_words(folder, len(local))
                    break
                if record is None and folder.casefold() not in wanted:
                    why = _untracked_words(folder)
                    break
        if why is None and check.latest is not None:
            zips = _zip_assets(check.latest)
            if len(zips) != 1:
                why = (
                    f"release {check.latest.tag} has {len(zips)} zip files; install the one "
                    f"you want with `wowlab addons install --asset`"
                    if zips
                    else f"release {check.latest.tag} has no zip archive to install"
                )
            else:
                data = fetch.archive(zips[0])
                archives.append(
                    (
                        addonmanager.Source(
                            repo=repo,
                            tag=check.latest.tag,
                            asset=zips[0].name,
                            url=zips[0].download_url,
                        ),
                        data,
                    )
                )
                continue
        skipped.append(AddonsSkipped(folders=list(check.folders), repo=repo, reason=why or ""))
    # Every folder a release would change or remove is checked, not only
    # the ones asked about: another folder of the same archive, or one an
    # earlier install from the same repository put in, may be pinned,
    # changed, or not wowlab's. Such a release is left out, and the rest
    # planned again.
    while True:
        made = addonmanager.plan(chosen, archives, store=store.path)
        held = [(i, _held_back(sp, wanted)) for i, sp in enumerate(made.sources)]
        out = [(i, why) for i, why in held if why is not None]
        if not out:
            break
        for i, why in out:
            sp = made.sources[i]
            skipped.append(
                AddonsSkipped(
                    folders=[f.folder for f in sp.folders if f.change != "kept"],
                    repo=sp.source.repo,
                    reason=why,
                )
            )
        gone = {i for i, _ in out}
        archives = [a for i, a in enumerate(archives) if i not in gone]
    report = _report(chosen, made, fetch, archive=None, skipped=skipped)
    if all_folders and not addonmanager.has_records(chosen):
        report = report.model_copy(update={"notes": [_NO_RECORDS_NOTE, *report.notes]})
    _finish(
        report,
        made=made,
        chosen=chosen,
        archives=archives,
        store=store,
        expect_archive=None,
        expect_plan=expect_plan,
        yes=yes,
        json_out=json_out,
        update=True,
    )


# ─── addons pin ──────────────────────────────────────────────────────────────


@addons_app.command("pin", short_help="Keep an addon's version so Update all skips it.")
@_handled
def addons_pin(
    addon: Annotated[
        str | None,
        typer.Argument(help="The addon folder to pin; none lists the pins."),
    ] = None,
    off: Annotated[bool, typer.Option("--off", help="Unpin it instead.")] = False,
    root: RootOpt = None,
    flavor: FlavorOpt = None,
    json_out: JsonOpt = False,
) -> None:
    """Pin an addon at its installed version, so `wowlab addons update`
    (Update all) leaves it alone; --off unpins it. With no addon, list the
    pins of the game version. Pins are kept in wowlab's data folder; nothing
    in the game folder changes, and `wowlab addons install` still installs a
    pinned addon when you name it.

    \f
    JSON: AddonsPinReport."""
    if addon is None and off:
        raise CliError("name the addon folder to unpin", EXIT_USAGE)
    _, chosen, lay = _open(root, flavor)
    changed = False
    folder: str | None = None
    if addon is not None:
        match = [a for a in lay.addons() if a.name.casefold() == addon.casefold()]
        if off:
            folder = match[0].name if match else addon
            changed = addonmanager.unpin(chosen, folder)
        else:
            if not match:
                raise CliError(f"no addon folder named {addon} under Interface/AddOns/", EXIT_USAGE)
            folder = match[0].name
            version = addonmanager.installed_version(chosen.path / addonmanager.ADDONS_DIR / folder)
            _, changed = addonmanager.pin(chosen, folder, version)
    pins = sorted(addonmanager.pins_of(chosen).values(), key=lambda p: p.folder.casefold())
    report = AddonsPinReport(
        flavor_folder=chosen.folder,
        folder=folder,
        pinned=None if folder is None else not off,
        changed=changed,
        pins=pins,
    )
    if json_out:
        _emit(report)
        return
    if folder is not None:
        if off:
            _say(f"{folder} is not pinned." + ("" if changed else " (It was not.)"))
        else:
            _say(f"{folder} is pinned" + ("." if changed else " already."))
    if not pins:
        _say("No addon is pinned.")
    for p in pins:
        _say(f"  {p.folder}  {p.version or 'no version'}  (pinned {p.pinned_at[:10]})")
