"""addonupdates: which versions are available for the addons asked about
(M25-24, ADR-0043; `wowlab addons updates`).

Two steps, so what is sent is decided before anything is sent:

1. `plan` (no network): for each folder the player asked about, the source
   it is checked at. A repository the player named wins; then a GitHub
   record of an addon manager that claims the folder (`addonsource`); then a
   GitHub address in the folder's TOC `X-` directives. Folders that name the
   same repository are asked about once (DBM's folders share one). A folder
   with no GitHub repository says which other site its TOC or record names
   (Wago, CurseForge), which wowlab does not ask yet, or that none is known.
2. `ask`: one request per repository, one at a time, at most `MAX_REQUESTS`
   in a run, through a `JsonGetter` (`addonfetch.get_json` for GitHub; a
   test's replay of recorded replies). A 403 or 429 (GitHub's rate limit),
   a 401 (the token refused), a refused redirect or address, or a host that
   cannot be reached stops the run: the repositories not yet asked say so.

What the player is shown: the latest release (newest, not a pre-release),
a newer pre-release when there is one, and whether a version in the
folders' TOCs agrees with it: `addonsource.versions_agree`, or the version
standing in the tag or the release's name between separators
(`addonsource.file_name_has_version`: `12.16.0` and Questie's
`v12.16.0+v1.1.7` agree). "Differs" is not "older": versions are not
ordered.

Nothing is downloaded or installed here.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Literal

from pydantic import BaseModel, ConfigDict

from wowlab_core import addonfetch, addongithub, addonsource, httpsget, layout
from wowlab_core.addongithub import GithubRelease, RepoFound
from wowlab_core.wtfconfig import fold_name

__all__ = [
    "MAX_REQUESTS",
    "Check",
    "CheckState",
    "Getter",
    "Planned",
    "ask",
    "github_getter",
    "plan",
    "standalone",
]

MAX_REQUESTS = 30

CheckState = Literal[
    "up_to_date",  # a TOC version agrees with the latest release
    "differs",  # the TOCs carry versions; none agrees with the latest release
    "unknown",  # the TOCs carry no version to compare
    "no_release",  # the repository lists no release (or only drafts)
    "not_found",  # GitHub has no such public repository (404)
    "rate_limited",  # GitHub answered 403 or 429
    "key_refused",  # GitHub answered 401: the kept token was refused
    "refused",  # wowlab refused the answer, its address or a redirect
    "unavailable",  # the host could not be reached, or another status
    "not_asked",  # the run stopped, or reached its request limit, first
    "no_source",  # no GitHub repository is known for the folder
    "ambiguous",  # the TOCs name more than one GitHub repository
]

_STOPS: frozenset[str] = frozenset({"rate_limited", "key_refused", "unavailable", "refused"})


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Planned(_Model):
    folders: tuple[str, ...]
    installed: tuple[str, ...]  # the `## Version:` values of the folders' TOCs
    repo: RepoFound | None
    # Other repositories the TOCs name, when more than one (none is chosen).
    repos_named: tuple[str, ...] = ()
    # Another site the folder's TOC or record names (`Wago`, `CurseForge`),
    # which wowlab does not ask yet.
    other_source: str | None = None


class Check(_Model):
    """One repository (or one folder with none), and what GitHub said."""

    folders: tuple[str, ...]
    installed: tuple[str, ...]
    repo: RepoFound | None
    repos_named: tuple[str, ...] = ()
    other_source: str | None = None
    state: CheckState
    status: int | None = None  # GitHub's HTTP status, when asked
    error: str | None = None
    latest: GithubRelease | None = None
    # A pre-release listed before the latest release (newer than it).
    newer_prerelease: GithubRelease | None = None
    releases: tuple[GithubRelease, ...] = ()


def _versions(addon: layout.Addon) -> list[str]:
    found: list[str] = []
    for toc in addon.tocs:
        if toc.matches_folder and toc.document is not None:
            value = toc.document.get("Version")
            if value and value.strip():
                found.append(value.strip())
    return found


def _other_source(addon: layout.Addon, records: Sequence[addonsource.RecordMatch]) -> str | None:
    for record in records:
        if (
            record.provider_known
            and record.provider
            and record.provider.casefold() != addongithub.SOURCE_ID
        ):
            return record.provider
    for toc in addon.tocs:
        if not toc.matches_folder or toc.document is None:
            continue
        if toc.document.get("X-Wago-ID"):
            return "Wago"
        if toc.document.get("X-Curse-Project-ID"):
            return "CurseForge"
    return None


def plan(
    addons: Sequence[layout.Addon],
    sources: addonsource.AddonSources | None,
    asked: Sequence[str] | None,
    repo: str | None = None,
) -> list[Planned]:
    """What `ask` will ask: for the folders named in `asked` (folded names;
    None for every folder), the repository each is checked at. `repo`, the
    player's, applies to every folder asked. A name that is no folder here
    raises `AddonFetchError` before anything is asked."""
    by_name = {fold_name(a.name): (i, a) for i, a in enumerate(addons)}
    if asked is None:
        chosen = list(enumerate(addons))
    else:
        missing = [n for n in asked if fold_name(n) not in by_name]
        if missing:
            raise addonfetch.AddonFetchError(
                f"no addon folder named {', '.join(missing)} under Interface/AddOns/; "
                "nothing was asked"
            )
        chosen = list(dict.fromkeys(by_name[fold_name(n)] for n in asked))
    player = None
    if repo is not None:
        named = addongithub.parse_repo(repo)
        if named is None:
            raise addonfetch.AddonFetchError(
                f"{repo!r} is not a GitHub repository (owner/repo, or its github.com address); "
                "nothing was asked"
            )
        player = RepoFound(repo=named, found_by="player")
    matches = {} if sources is None else {(m.manager, m.record_id): m for m in sources.records}
    grouped: dict[str, Planned] = {}
    out: list[Planned | str] = []
    for index, addon in chosen:
        records: list[addonsource.RecordMatch] = []
        if sources is not None and index < len(sources.folders):
            where = sources.folders[index]
            records = [matches[(c.manager, c.record_id)] for c in where.claims]
        found = player
        named_repos: tuple[str, ...] = ()
        if found is None:
            for record in records:
                from_record = addongithub.repo_from_record(record)
                if from_record is not None:
                    found = RepoFound(repo=from_record, found_by="record", directive=record.manager)
                    break
        if found is None:
            found, named_repos = addongithub.repo_from_toc(addon)
        versions = _versions(addon)
        if found is None:
            out.append(
                Planned(
                    folders=(addon.name,),
                    installed=tuple(dict.fromkeys(versions)),
                    repo=None,
                    repos_named=named_repos,
                    other_source=_other_source(addon, records),
                )
            )
            continue
        key = found.repo.lower()
        if key in grouped:
            old = grouped[key]
            grouped[key] = old.model_copy(
                update={
                    "folders": (*old.folders, addon.name),
                    "installed": tuple(dict.fromkeys((*old.installed, *versions))),
                }
            )
            continue
        grouped[key] = Planned(
            folders=(addon.name,), installed=tuple(dict.fromkeys(versions)), repo=found
        )
        out.append(key)
    return [grouped[item] if isinstance(item, str) else item for item in out]


def standalone(repo: str) -> Planned:
    """A repository the player named with no folder: its releases only."""
    named = addongithub.parse_repo(repo)
    if named is None:
        raise addonfetch.AddonFetchError(
            f"{repo!r} is not a GitHub repository (owner/repo, or its github.com address); "
            "nothing was asked"
        )
    return Planned(folders=(), installed=(), repo=RepoFound(repo=named, found_by="player"))


Getter = Callable[[str], addonfetch.SourceReply]


def github_getter(key: addonfetch.SourceKey | None) -> Getter:
    """Ask GitHub's API through `addonfetch.get_json`, with `key` when given."""
    src = addonfetch.source(addongithub.SOURCE_ID)

    def get(url: str) -> addonfetch.SourceReply:
        return addonfetch.get_json(
            src,
            url,
            key,
            accept=addongithub.ACCEPT,
            headers={"X-GitHub-Api-Version": addongithub.API_VERSION},
        )

    return get


def _agrees(installed: Sequence[str], release: GithubRelease) -> bool:
    names = [release.tag, *([release.name] if release.name else [])]
    return any(
        addonsource.versions_agree(v, n) or addonsource.file_name_has_version(n, v) is True
        for v in installed
        for n in names
    )


def _answered(planned: Planned, reply: addonfetch.SourceReply) -> Check:
    base = planned.model_dump()
    if reply.status == 404:
        return Check(**base, state="not_found", status=404)
    if reply.status == 401:
        return Check(**base, state="key_refused", status=401)
    if reply.status in (403, 429):
        return Check(**base, state="rate_limited", status=reply.status)
    if reply.status != 200:
        return Check(**base, state="unavailable", status=reply.status)
    try:
        releases = addongithub.parse_releases(reply.data)
    except addonfetch.AddonFetchError as exc:
        return Check(**base, state="refused", status=200, error=str(exc))
    latest = next((r for r in releases if not r.prerelease), None)
    newer: GithubRelease | None = None
    for r in releases:
        if r is latest:
            break
        if r.prerelease:
            newer = r
            break
    if not releases:
        state: CheckState = "no_release"
    elif latest is None or not planned.installed:
        state = "unknown"
    else:
        state = "up_to_date" if _agrees(planned.installed, latest) else "differs"
    return Check(
        **base,
        state=state,
        status=200,
        latest=latest,
        newer_prerelease=newer,
        releases=releases,
    )


def ask(planned: Sequence[Planned], get: Getter, max_requests: int = MAX_REQUESTS) -> list[Check]:
    """Ask about each planned repository, one at a time, in order."""
    checks: list[Check] = []
    stopped: str | None = None
    made = 0
    for item in planned:
        base = item.model_dump()
        if item.repo is None:
            state: CheckState = "ambiguous" if len(item.repos_named) > 1 else "no_source"
            checks.append(Check(**base, state=state))
            continue
        if stopped is not None:
            checks.append(Check(**base, state="not_asked", error=stopped))
            continue
        if made >= max_requests:
            checks.append(
                Check(**base, state="not_asked", error=f"a run asks at most {max_requests}")
            )
            continue
        made += 1
        try:
            reply = get(addongithub.releases_url(item.repo.repo))
        except httpsget.HttpsRefusedError as exc:
            check = Check(**base, state="refused", error=str(exc))
        except httpsget.HttpsUnavailableError as exc:
            check = Check(**base, state="unavailable", error=str(exc))
        except addonfetch.AddonFetchError as exc:
            check = Check(**base, state="refused", error=str(exc))
        else:
            check = _answered(item, reply)
        checks.append(check)
        if check.state in _STOPS:
            stopped = f"the run stopped after GitHub's answer for {item.repo.repo}"
    return checks
