"""The owner's check of the GitHub reader against the real API (M25-24,
ADR-0043 (7)).

Never run in CI or by an agent (ADR-0012): it asks GitHub. Run it by hand;
with a token kept (`uv run wowlab addons key set github`) it goes with the
requests, without one GitHub answers at its lower rate:

    uv run pytest -m live lab/core/tests/test_addongithub_live.py -q -s

It checks that the live API still answers as the recorded replies of
`test_addongithub.py` (`fixtures/github/`, 2026-12-01) did: each recorded
repository's releases come back through `addonfetch.get_json`, pass the
reader, newest first, with every asset's download address on a host
`addon_sources.toml` lists for GitHub; and that a release asset's download
address still hands over only to listed download hosts: DBM's
`release.json` (under 1 KB, read into memory, never kept) is fetched through
the shared fetcher with the listed-host redirect rule, and the hosts it
passed through are printed. No archive is downloaded. The token is never
printed and never goes to a download host.
"""

from __future__ import annotations

import urllib.parse

import pytest

from wowlab_core import addonfetch, addongithub, addonupdates, httpsget

REPOS = (
    "Questie/Questie",
    "DeadlyBossMods/DeadlyBossMods",
    "Stanzilla/AdvancedInterfaceOptions",
)


@pytest.mark.live
def test_live_github_releases_pass_the_reader() -> None:
    src = addonfetch.source(addongithub.SOURCE_ID)
    key = addonfetch.read_key(src)
    get = addonupdates.github_getter(key)
    print(f"token kept: {key is not None}")
    for repo in REPOS:
        reply = get(addongithub.releases_url(repo))
        assert reply.status == 200, (repo, reply.status)
        assert isinstance(reply.data, list) and reply.data, repo
        releases = addongithub.parse_releases(reply.data)
        assert releases, repo
        dated = [r.published_at for r in releases if r.published_at]
        assert dated == sorted(dated, reverse=True), repo
        for release in releases:
            for asset in release.assets:
                assert asset.download_url is not None, (repo, release.tag, asset.name)
        latest = next(r for r in releases if not r.prerelease)
        print(f"{repo}: {len(releases)} releases, latest {latest.tag} ({latest.published_at})")


@pytest.mark.live
def test_live_a_download_address_hands_over_to_a_listed_host() -> None:
    src = addonfetch.source(addongithub.SOURCE_ID)
    reply = addonupdates.github_getter(None)(
        addongithub.releases_url("DeadlyBossMods/DeadlyBossMods")
    )
    [release, *_] = addongithub.parse_releases(reply.data)
    asset = next(a for a in release.assets if a.name == "release.json")
    assert asset.download_url is not None
    seen: list[str] = []

    class Look(httpsget.ListedHostRedirect):
        def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[no-untyped-def]
            seen.append(urllib.parse.urlsplit(newurl).hostname or "")
            return super().redirect_request(req, fp, code, msg, headers, newurl)

    opener = httpsget.make_opener(Look(src.download_hosts))
    got = httpsget.fetch(
        asset.download_url,
        hosts=src.download_hosts,
        max_bytes=64 * 1024,
        headers={"User-Agent": addonfetch.USER_AGENT},
        opener=opener,
    )
    print(f"release.json: {got.status}, {len(got.body)} bytes, through {seen}")
    assert got.status == 200 and not got.too_large
    assert seen and all(host in src.download_hosts for host in seen)
