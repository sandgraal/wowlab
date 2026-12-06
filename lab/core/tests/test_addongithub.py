"""The GitHub reader and the update check (M25-24, ADR-0043 (1), (4), (7)).

Graded on GitHub's recorded replies (`fixtures/github/`, three public addon
repositories on 2026-12-01, personal data removed; provenance rows in the
fixtures index): what is read from each release and asset, and what the
check says against a version. Where a repository comes from (a TOC, a
manager's record) is graded on folders built in `tmp_path` and records
built here; the hostile and boundary answers (a draft, an address off
GitHub's hosts, statuses, an answer that is not a list) are constructed,
and their test ids say so. Nothing here touches the network: the check is
given a replay of the recordings in place of GitHub.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from wowlab_core import addonfetch, addongithub, addonsource, addonupdates, httpsget, layout

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "github"
RECORDED = {
    "Questie/Questie": FIXTURES / "Questie--Questie.2026-12-01.json",
    "DeadlyBossMods/DeadlyBossMods": FIXTURES / "DeadlyBossMods--DeadlyBossMods.2026-12-01.json",
    "Stanzilla/AdvancedInterfaceOptions": FIXTURES
    / "Stanzilla--AdvancedInterfaceOptions.2026-12-01.json",
}


def _data(repo: str) -> Any:
    return json.loads(RECORDED[repo].read_bytes())


class Replay:
    """GitHub, replayed from the recordings; any repository not recorded
    answers `missing` (404 by default). Records every address asked."""

    def __init__(self, statuses: dict[str, int] | None = None, missing: int = 404) -> None:
        self.asked: list[str] = []
        self.statuses = statuses or {}
        self.missing = missing

    def __call__(self, url: str) -> addonfetch.SourceReply:
        self.asked.append(url)
        for repo, path in RECORDED.items():
            if url == addongithub.releases_url(repo):
                status = self.statuses.get(repo, 200)
                if status != 200:
                    return addonfetch.SourceReply(status=status)
                return addonfetch.SourceReply(status=200, data=json.loads(path.read_bytes()))
        return addonfetch.SourceReply(status=self.missing)


# ─── reading the recorded replies ────────────────────────────────────────────


def test_questie_releases_are_read_newest_first() -> None:
    releases = addongithub.parse_releases(_data("Questie/Questie"))
    assert len(releases) == 10
    first = releases[0]
    assert first.tag == "bundle/v12.16.0+v1.1.7"
    assert first.name == "v12.16.0+v1.1.7"
    assert first.prerelease is False
    assert first.published_at == "2026-11-28T09:49:40Z"
    assert first.page_url is not None and first.page_url.startswith("https://github.com/Questie/")
    names = [a.name for a in first.assets]
    assert names == ["Questie-v12.16.0+v1.1.7.zip", "release.json"]
    zipped = first.assets[0]
    assert zipped.size == 88969164
    assert zipped.content_type == "application/zip"
    assert zipped.download_url == (
        "https://github.com/Questie/Questie/releases/download/bundle/v12.16.0%2Bv1.1.7/"
        "Questie-v12.16.0%2Bv1.1.7.zip"
    )
    assert zipped.sha256 == "79afc3b794bc56059d7d8fda26f635167396cef6f699633c29181bcc30095d6c"
    assert [r.published_at for r in releases] == sorted(
        (r.published_at for r in releases), reverse=True
    )


def test_every_recorded_asset_is_on_a_listed_download_host() -> None:
    for repo in RECORDED:
        for release in addongithub.parse_releases(_data(repo)):
            assert release.assets, (repo, release.tag)
            for asset in release.assets:
                assert asset.download_url is not None and not asset.download_refused
                assert asset.sha256 is not None and len(asset.sha256) == 64


def test_one_zip_per_game_type_is_kept_as_listed() -> None:
    [latest, *_] = addongithub.parse_releases(_data("Stanzilla/AdvancedInterfaceOptions"))
    assert [a.name for a in latest.assets] == [
        "AdvancedInterfaceOptions-2.1.14-cata.zip",
        "AdvancedInterfaceOptions-2.1.14-classic.zip",
        "AdvancedInterfaceOptions-2.1.14.zip",
        "release.json",
    ]


def test_nothing_personal_is_read_into_a_release() -> None:
    dumped = json.dumps(
        [r.model_dump() for r in addongithub.parse_releases(_data("DeadlyBossMods/DeadlyBossMods"))]
    )
    for absent in ('"author"', '"uploader"', '"body"', "avatar", "login"):
        assert absent not in dumped


def test_a_draft_is_skipped_and_an_address_off_github_is_dropped_constructed() -> None:
    data = _data("DeadlyBossMods/DeadlyBossMods")[:2]
    data[0] = {**data[0], "draft": True}
    asset = data[1]["assets"][0]
    data[1]["assets"] = [
        {**asset, "browser_download_url": "https://evil.example.org/DBM.zip"},
        {**asset, "browser_download_url": "http://github.com/x/y/releases/download/1/a.zip"},
        {**asset, "browser_download_url": 7, "digest": "md5:abc"},
        {"name": None},
        "not an asset",
    ]
    data[1]["html_url"] = "https://evil.example.org/release"
    [release] = addongithub.parse_releases(data)
    assert release.tag == "12.1.25" and release.page_url is None
    assert [a.download_url for a in release.assets] == [None, None, None]
    assert [a.download_refused for a in release.assets] == [True, True, True]
    assert release.assets[2].sha256 is None


@pytest.mark.parametrize(
    "data", [{"message": "Not Found"}, "text", None], ids=["object", "string", "null"]
)
def test_an_answer_that_is_not_a_list_is_refused_constructed(data: Any) -> None:
    with pytest.raises(addonfetch.AddonFetchError, match="not a list"):
        addongithub.parse_releases(data)


def test_very_many_assets_are_capped_constructed() -> None:
    [release] = _data("Questie/Questie")[:1]
    release["assets"] = release["assets"][:1] * (addongithub.MAX_ASSETS + 20)
    [parsed] = addongithub.parse_releases([release])
    assert len(parsed.assets) == addongithub.MAX_ASSETS


# ─── naming a repository ─────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("text", "repo"),
    [
        ("Questie/Questie", "Questie/Questie"),
        ("https://github.com/Questie/Questie", "Questie/Questie"),
        ("https://github.com/Questie/Questie.git", "Questie/Questie"),
        ("https://www.github.com/Questie/Questie/issues?q=1#x", "Questie/Questie"),
        ("  Stanzilla/AdvancedInterfaceOptions  ", "Stanzilla/AdvancedInterfaceOptions"),
        ("https://github.com/Questie", None),
        ("https://github.com/sponsors/someone", None),
        ("https://gitlab.com/a/b", None),
        ("https://github.com.evil.org/a/b", None),
        ("https://github.com:444/a/b", None),
        ("https://me@github.com/a/b", None),
        ("a/b/c", None),
        ("-a/b", None),
        ("a/..", None),
        ("a/b c", None),
        ("../b", None),
        ("", None),
    ],
)
def test_parse_repo(text: str, repo: str | None) -> None:
    assert addongithub.parse_repo(text) == repo


def test_the_address_asked_names_only_the_repository() -> None:
    assert addongithub.releases_url("Questie/Questie") == (
        "https://api.github.com/repos/Questie/Questie/releases?per_page=10"
    )
    with pytest.raises(ValueError):
        addongithub.releases_url("https://github.com/Questie/Questie")


def _addon(tmp_path: Path, name: str, toc: str) -> layout.Addon:
    folder = tmp_path / "Interface" / "AddOns" / name
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{name}.toc").write_text(toc, encoding="utf-8")
    flavor = tmp_path
    (flavor / ".flavor.info").write_text("constructed\n", encoding="utf-8")
    lay = layout.Layout(flavor)
    [addon] = [a for a in lay.addons() if a.name == name]
    return addon


def test_a_repository_in_a_toc_is_found_constructed(tmp_path: Path) -> None:
    addon = _addon(
        tmp_path,
        "Questie",
        "## Title: Questie\n## Version: 12.16.0\n"
        "## X-Website: https://github.com/Questie/Questie\nQuestie.lua\n",
    )
    found, named = addongithub.repo_from_toc(addon)
    assert found is not None
    assert (found.repo, found.found_by, found.directive) == ("Questie/Questie", "toc", "X-Website")
    assert named == ("Questie/Questie",)


def test_two_repositories_in_a_toc_choose_none_constructed(tmp_path: Path) -> None:
    addon = _addon(
        tmp_path,
        "Two",
        "## X-Website: https://github.com/a/one\n## X-Source: https://github.com/b/two\n",
    )
    found, named = addongithub.repo_from_toc(addon)
    assert found is None and named == ("a/one", "b/two")


def test_a_github_profile_or_another_site_is_no_repository_constructed(tmp_path: Path) -> None:
    addon = _addon(
        tmp_path,
        "Other",
        "## X-Website: https://github.com/someone\n## X-Curse-Project-ID: 61621\n"
        "## Author: https://github.com/a/b\n",
    )
    assert addongithub.repo_from_toc(addon) == (None, ())


# ─── the check ───────────────────────────────────────────────────────────────


def _planned(repo: str, *installed: str, folders: tuple[str, ...] = ("X",)) -> addonupdates.Planned:
    return addonupdates.Planned(
        folders=folders,
        installed=installed,
        repo=addongithub.RepoFound(repo=repo, found_by="player"),
    )


@pytest.mark.parametrize(
    ("repo", "installed", "state"),
    [
        ("Questie/Questie", "12.16.0", "up_to_date"),  # against `v12.16.0+v1.1.7`
        ("Questie/Questie", "12.15.0", "differs"),
        ("DeadlyBossMods/DeadlyBossMods", "12.1.26", "up_to_date"),
        ("DeadlyBossMods/DeadlyBossMods", "12.1.11", "differs"),  # the owner's DBM-Core
        ("DeadlyBossMods/DeadlyBossMods", "r264", "differs"),
        ("Stanzilla/AdvancedInterfaceOptions", "v2.1.14", "up_to_date"),
    ],
)
def test_the_latest_release_against_a_toc_version(repo: str, installed: str, state: str) -> None:
    [check] = addonupdates.ask([_planned(repo, installed)], Replay())
    assert check.state == state
    assert check.status == 200 and check.latest is not None
    assert check.latest.tag == addongithub.parse_releases(_data(repo))[0].tag
    assert check.newer_prerelease is None
    assert len(check.releases) == 10


def test_no_toc_version_is_unknown() -> None:
    [check] = addonupdates.ask([_planned("Questie/Questie")], Replay())
    assert check.state == "unknown" and check.latest is not None


def test_a_newer_prerelease_is_named_beside_the_latest_constructed() -> None:
    data = _data("DeadlyBossMods/DeadlyBossMods")
    data[0] = {**data[0], "prerelease": True, "tag_name": "12.1.27-alpha", "name": "12.1.27-alpha"}

    def get(url: str) -> addonfetch.SourceReply:
        return addonfetch.SourceReply(status=200, data=data)

    [check] = addonupdates.ask([_planned("DeadlyBossMods/DeadlyBossMods", "12.1.25")], get)
    assert check.state == "up_to_date"
    assert check.latest is not None and check.latest.tag == "12.1.25"
    assert check.newer_prerelease is not None and check.newer_prerelease.tag == "12.1.27-alpha"


def test_no_release_constructed() -> None:
    [check] = addonupdates.ask(
        [_planned("a/b", "1.0")], lambda url: addonfetch.SourceReply(status=200, data=[])
    )
    assert check.state == "no_release" and check.latest is None


@pytest.mark.parametrize(
    ("status", "state", "stops"),
    [
        (404, "not_found", False),
        (401, "key_refused", True),
        (403, "rate_limited", True),
        (429, "rate_limited", True),
        (500, "unavailable", True),
    ],
)
def test_a_status_says_what_happened_and_may_stop_the_run_constructed(
    status: int, state: str, stops: bool
) -> None:
    replay = Replay(statuses={"Questie/Questie": status})
    planned = [_planned("Questie/Questie", "1"), _planned("DeadlyBossMods/DeadlyBossMods", "1")]
    first, second = addonupdates.ask(planned, replay)
    assert first.state == state and first.status == status
    if stops:
        assert second.state == "not_asked" and len(replay.asked) == 1
        assert second.error is not None and "Questie/Questie" in second.error
    else:
        assert second.state == "differs" and len(replay.asked) == 2


@pytest.mark.parametrize(
    ("error", "state"),
    [
        (httpsget.HttpsRefusedError("the answer pointed to another address"), "refused"),
        (
            httpsget.HttpsUnavailableError("api.github.com", "the connection timed out"),
            "unavailable",
        ),
        (addonfetch.AddonFetchError("GitHub's answer was larger than wowlab reads"), "refused"),
    ],
    ids=["redirect", "unreachable", "oversize"],
)
def test_a_refusal_stops_the_run_constructed(error: Exception, state: str) -> None:
    asked: list[str] = []

    def get(url: str) -> addonfetch.SourceReply:
        asked.append(url)
        raise error

    first, second = addonupdates.ask([_planned("Questie/Questie", "1"), _planned("a/b", "1")], get)
    assert first.state == state and first.error == str(error)
    assert second.state == "not_asked" and len(asked) == 1


def test_a_run_asks_at_most_its_limit_constructed() -> None:
    replay = Replay(missing=404)
    planned = [_planned(f"owner/repo{n}", "1") for n in range(5)]
    checks = addonupdates.ask(planned, replay, max_requests=3)
    assert [c.state for c in checks] == ["not_found"] * 3 + ["not_asked"] * 2
    assert len(replay.asked) == 3
    assert addonupdates.MAX_REQUESTS == 30


# ─── the plan: which folders, which repository, asked once ───────────────────


def _record(**kw: Any) -> addonsource.RecordMatch:
    base: dict[str, Any] = {
        "manager": "WowUp",
        "record_id": "constructed",
        "name": "Questie",
        "provider": "GitHub",
        "provider_known": True,
        "external_url": "https://github.com/Questie/Questie",
        "installed_version": "12.16.0",
        "latest_version": None,
        "update_available": None,
        "ignored": None,
        "installation": "this_folder",
        "installation_folder": None,
        "folders_here": ("Questie",),
        "folders_missing": (),
        "same_name_here": (),
        "toc_versions": (),
        "version_check": "unknown",
        "stale": False,
        "stale_why": (),
    }
    return addonsource.RecordMatch(**{**base, **kw})


def _sources(addons: list[layout.Addon], records: list[addonsource.RecordMatch]) -> Any:
    from wowlab_core.wtfconfig import fold_name

    folders = []
    for addon in addons:
        claims = tuple(
            addonsource.Claim(manager=r.manager, record_id=r.record_id)
            for r in records
            if fold_name(addon.name) in {fold_name(f) for f in r.folders_here}
        )
        folders.append(
            addonsource.FolderSource(
                folder=addon.name, claims=claims, same_name_as=(), unclaimed=None, lab_addon=False
            )
        )
    return addonsource.AddonSources(
        files=(), scopes=(), records=tuple(records), folders=tuple(folders)
    )


def _tree(tmp_path: Path) -> list[layout.Addon]:
    """Five folders (constructed): two that name DBM's repository, one
    Questie with no address, one Wago addon, one with no source."""
    tocs = {
        "DBM-Core": "## Version: 12.1.11\n## X-Website: https://github.com/DeadlyBossMods/DeadlyBossMods\n",
        "DBM-GUI": "## Version: 12.1.11\n## X-Website: https://github.com/DeadlyBossMods/DeadlyBossMods\n",
        "Questie": "## Version: 12.16.0\n",
        "Baganator": "## Version: 850\n## X-Wago-ID: Rn6VLLGd\n",
        "Plain": "## Version: 1\n",
    }
    for name, toc in tocs.items():
        folder = tmp_path / "Interface" / "AddOns" / name
        folder.mkdir(parents=True)
        (folder / f"{name}.toc").write_text(toc, encoding="utf-8")
    (tmp_path / ".flavor.info").write_text("constructed\n", encoding="utf-8")
    return list(layout.Layout(tmp_path).addons())


def test_every_folder_is_planned_and_a_shared_repository_asked_once_constructed(
    tmp_path: Path,
) -> None:
    addons = _tree(tmp_path)
    sources = _sources(addons, [_record()])
    planned = addonupdates.plan(addons, sources, None)
    by_folders = {p.folders: p for p in planned}
    assert set(by_folders) == {
        ("Baganator",),
        ("DBM-Core", "DBM-GUI"),
        ("Plain",),
        ("Questie",),
    }
    dbm = by_folders[("DBM-Core", "DBM-GUI")]
    assert dbm.repo is not None and dbm.repo.repo == "DeadlyBossMods/DeadlyBossMods"
    assert dbm.installed == ("12.1.11",)
    questie = by_folders[("Questie",)]
    assert questie.repo is not None and questie.repo.found_by == "record"
    assert questie.repo.directive == "WowUp"
    assert by_folders[("Baganator",)].repo is None
    assert by_folders[("Baganator",)].other_source == "Wago"
    assert by_folders[("Plain",)].other_source is None
    replay = Replay()
    checks = addonupdates.ask(planned, replay)
    assert sorted(replay.asked) == sorted(
        addongithub.releases_url(r) for r in ("DeadlyBossMods/DeadlyBossMods", "Questie/Questie")
    )
    states = {c.folders: c.state for c in checks}
    assert states == {
        ("Baganator",): "no_source",
        ("DBM-Core", "DBM-GUI"): "differs",
        ("Plain",): "no_source",
        ("Questie",): "up_to_date",
    }


def test_only_the_folders_asked_are_planned_constructed(tmp_path: Path) -> None:
    addons = _tree(tmp_path)
    planned = addonupdates.plan(addons, _sources(addons, []), ["dbm-core"])
    assert [p.folders for p in planned] == [("DBM-Core",)]
    replay = Replay()
    addonupdates.ask(planned, replay)
    assert replay.asked == [addongithub.releases_url("DeadlyBossMods/DeadlyBossMods")]


def test_a_repository_named_by_the_player_wins_constructed(tmp_path: Path) -> None:
    addons = _tree(tmp_path)
    [planned] = addonupdates.plan(addons, None, ["Plain"], "https://github.com/a/b")
    assert planned.repo is not None
    assert (planned.repo.repo, planned.repo.found_by) == ("a/b", "player")


def test_a_folder_that_is_not_here_is_refused_before_asking_constructed(tmp_path: Path) -> None:
    addons = _tree(tmp_path)
    with pytest.raises(addonfetch.AddonFetchError, match="no addon folder named Nope"):
        addonupdates.plan(addons, None, ["Plain", "Nope"])
    with pytest.raises(addonfetch.AddonFetchError, match="is not a GitHub repository"):
        addonupdates.plan(addons, None, ["Plain"], "not a repo")
    with pytest.raises(addonfetch.AddonFetchError, match="is not a GitHub repository"):
        addonupdates.standalone("https://gitlab.com/a/b")


def test_a_record_of_another_site_names_it_constructed(tmp_path: Path) -> None:
    addons = _tree(tmp_path)
    record = _record(
        provider="CurseForge",
        external_url="https://www.curseforge.com/wow/addons/x",
        folders_here=("Plain",),
    )
    [planned] = addonupdates.plan(addons, _sources(addons, [record]), ["Plain"])
    assert planned.repo is None and planned.other_source == "CurseForge"
