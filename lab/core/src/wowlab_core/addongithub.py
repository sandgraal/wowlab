"""addongithub: an addon's releases on GitHub (M25-24, ADR-0043 (1)).

The first addon source. Where a repository comes from:

- the player names it (`owner/repo`, or its `https://github.com/owner/repo`
  address);
- an addon manager's record of the folder (`addonsource`) whose provider is
  GitHub and whose `externalUrl` is the repository's address (WowUp's
  GitHub provider; how it writes the field is **[verify]**: no GitHub record
  has been captured);
- a TOC `## X-…:` directive of the folder whose value is the repository's
  address (`## X-Website: https://github.com/owner/repo`). An address of a
  user, an organisation or a GitHub page that is not a repository is not
  one.

What is asked: `GET https://api.github.com/repos/<owner>/<repo>/releases`,
`per_page=RELEASES_PER_PAGE`, with `Accept: application/vnd.github+json` and
GitHub's API version header; the player's token, when one is kept, goes as
`Authorization: Bearer …` to that host only. GitHub lists releases newest
first. Nothing else about the install is sent: the repository's owner and
name are the only things the request carries (ADR-0043 (4)).

What is read from each release (recorded 2026-12-01, fixtures
`github/*.2026-12-01.json`): `tag_name`, `name`, `draft`, `prerelease`,
`published_at`, `html_url`, and from each asset `name`, `size`,
`content_type`, `browser_download_url` and `digest` (`sha256:<hex>`).
Everything else, `author`, `uploader` and `body` included, is left alone. A
download address that is not https on one of GitHub's listed download hosts
is dropped (`download_url` None, `download_refused` True), so nothing later
fetches from it. Draft releases (GitHub shows them only to the repository's
writers) are skipped.
"""

from __future__ import annotations

import re
import urllib.parse
from collections.abc import Sequence
from typing import Any

from pydantic import BaseModel, ConfigDict

from wowlab_core import addonfetch, httpsget, layout
from wowlab_core.addonsource import RecordMatch

__all__ = [
    "API_VERSION",
    "MAX_ASSETS",
    "RELEASES_PER_PAGE",
    "SOURCE_ID",
    "GithubAsset",
    "GithubRelease",
    "RepoFound",
    "parse_releases",
    "parse_repo",
    "releases_url",
    "repo_from_record",
    "repo_from_toc",
]

SOURCE_ID = "github"
API_VERSION = "2022-11-28"
ACCEPT = "application/vnd.github+json"
RELEASES_PER_PAGE = 10
MAX_ASSETS = 50
_TEXT_MAX = 300

# GitHub's rules for names: an owner is 1 to 39 letters, digits and single
# hyphens; a repository 1 to 100 letters, digits, `.`, `_` and `-`, and never
# `.` or `..`.
_OWNER = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9]|-(?=[A-Za-z0-9])){0,38}")
_REPO = re.compile(r"[A-Za-z0-9._-]{1,100}")
_DIGEST = re.compile(r"sha256:([0-9a-f]{64})")
# Paths under github.com that are GitHub's own pages, not an owner.
_NOT_OWNERS = frozenset(
    {
        "about",
        "apps",
        "collections",
        "enterprise",
        "explore",
        "features",
        "issues",
        "login",
        "marketplace",
        "notifications",
        "orgs",
        "pricing",
        "pulls",
        "search",
        "settings",
        "site",
        "sponsors",
        "topics",
        "users",
    }
)


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class GithubAsset(_Model):
    name: str
    size: int | None
    content_type: str | None
    # None when the address GitHub gave is not on a listed download host.
    download_url: str | None
    download_refused: bool = False
    sha256: str | None  # from `digest`, when it is `sha256:<64 hex>`


class GithubRelease(_Model):
    tag: str
    name: str | None
    prerelease: bool
    published_at: str | None  # as written (ISO 8601)
    page_url: str | None  # `html_url`, on github.com only
    assets: tuple[GithubAsset, ...]


class RepoFound(_Model):
    repo: str  # `owner/repo`, as written
    # `player`: named on the command line; `record`: an addon manager's
    # record; `toc`: a TOC directive (`directive` names it).
    found_by: str
    directive: str | None = None


def parse_repo(text: str) -> str | None:
    """`owner/repo` from `owner/repo` or a `https://github.com/owner/repo…`
    address (a trailing `.git`, path, query or fragment dropped); None when
    `text` names no repository."""
    text = text.strip()
    if text.lower().startswith(("https://", "http://")):
        try:
            parts = urllib.parse.urlsplit(text)
            port = parts.port
        except ValueError:
            return None
        if (parts.hostname or "") not in ("github.com", "www.github.com") or port is not None:
            return None
        if parts.username is not None or parts.password is not None:
            return None
        bits = [b for b in parts.path.split("/") if b]
    else:
        bits = text.split("/")
        if len(bits) != 2:
            return None
    if len(bits) < 2:
        return None
    owner, repo = bits[0], bits[1]
    if repo.lower().endswith(".git"):
        repo = repo[:-4]
    if (
        not _OWNER.fullmatch(owner)
        or owner.lower() in _NOT_OWNERS
        or not _REPO.fullmatch(repo)
        or repo in (".", "..")
    ):
        return None
    return f"{owner}/{repo}"


def releases_url(repo: str) -> str:
    """The address wowlab asks for `repo`'s releases."""
    checked = parse_repo(repo)
    if checked is None or checked != repo:
        raise ValueError(f"{repo!r} is not owner/repo")
    owner, name = checked.split("/")
    host = sorted(addonfetch.source(SOURCE_ID).api_hosts)[0]
    return (
        f"https://{host}/repos/{urllib.parse.quote(owner, safe='')}/"
        f"{urllib.parse.quote(name, safe='')}/releases?per_page={RELEASES_PER_PAGE}"
    )


def repo_from_record(match: RecordMatch) -> str | None:
    """The repository a manager's record names, when its provider is GitHub."""
    if (match.provider or "").casefold() != "github" or not match.external_url:
        return None
    return parse_repo(match.external_url)


def repo_from_toc(addon: layout.Addon) -> tuple[RepoFound | None, tuple[str, ...]]:
    """The one repository the folder's TOCs name in an `X-` directive, and
    every distinct one they name (two or more: none is chosen)."""
    found: dict[str, tuple[str, str]] = {}
    for toc in addon.tocs:
        if not toc.matches_folder or toc.document is None:
            continue
        for directive in toc.document.directives:
            if not directive.key.lower().startswith("x-"):
                continue
            repo = parse_repo(directive.value)
            if repo is not None:
                found.setdefault(repo.lower(), (repo, directive.key))
    named = tuple(spelled for spelled, _ in found.values())
    if len(found) != 1:
        return None, named
    ((repo, key),) = found.values()
    return RepoFound(repo=repo, found_by="toc", directive=key), named


def _text(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    value = value.strip()
    return value[:_TEXT_MAX] if value else None


def _int(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def _download(value: Any, hosts: frozenset[str]) -> tuple[str | None, bool]:
    if not isinstance(value, str) or len(value) > 2048:
        return None, value is not None
    try:
        httpsget.check_url(value, hosts)
    except httpsget.HttpsRefusedError:
        return None, True
    return value, False


def _page(value: Any) -> str | None:
    if not isinstance(value, str) or len(value) > 2048:
        return None
    try:
        httpsget.check_url(value, {"github.com"})
    except httpsget.HttpsRefusedError:
        return None
    return value


def _asset(entry: Any, hosts: frozenset[str]) -> GithubAsset | None:
    if not isinstance(entry, dict):
        return None
    name = _text(entry.get("name"))
    if name is None:
        return None
    url, refused = _download(entry.get("browser_download_url"), hosts)
    digest = entry.get("digest")
    found = _DIGEST.fullmatch(digest) if isinstance(digest, str) else None
    return GithubAsset(
        name=name,
        size=_int(entry.get("size")),
        content_type=_text(entry.get("content_type")),
        download_url=url,
        download_refused=refused,
        sha256=found.group(1) if found else None,
    )


def parse_releases(data: Any) -> tuple[GithubRelease, ...]:
    """The releases of one `GET /repos/…/releases` answer, newest first, as
    GitHub listed them; drafts and entries that are not releases skipped.
    An answer that is not a list raises `AddonFetchError`."""
    if not isinstance(data, list):
        raise addonfetch.AddonFetchError("GitHub's answer was not a list of releases")
    hosts = addonfetch.source(SOURCE_ID).download_hosts
    releases: list[GithubRelease] = []
    for entry in data:
        if not isinstance(entry, dict) or entry.get("draft") is True:
            continue
        tag = _text(entry.get("tag_name"))
        if tag is None:
            continue
        raw_assets = entry.get("assets")
        assets: Sequence[Any] = raw_assets[:MAX_ASSETS] if isinstance(raw_assets, list) else ()
        releases.append(
            GithubRelease(
                tag=tag,
                name=_text(entry.get("name")),
                prerelease=entry.get("prerelease") is True,
                published_at=_text(entry.get("published_at")),
                page_url=_page(entry.get("html_url")),
                assets=tuple(a for a in (_asset(x, hosts) for x in assets) if a is not None),
            )
        )
    return tuple(releases)
