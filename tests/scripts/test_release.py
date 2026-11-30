"""Grades for the release pipeline (M13-03, ADR-0031).

Two halves. The workflow tests read `.github/workflows/release.yml` as data
and pin what `security-reviewer` signs off on: the trigger, the token's
reach (read-only everywhere; `contents: write`, and since M16-43
`id-token: write` and `attestations: write` for the provenance attestation,
on the release job only; since M16-32 `id-token: write` alone on the
PyPI job, in the `release` environment),
action commits pinned, no secret but the job token, and the version check
standing between a tag and a release. The script tests grade
`scripts/release_check.py`, which does the checking. The last section
(M13-47) keeps the release notes' `--json` model list in step with the
models the CLI's help names, on every PR rather than only on a release
branch.

Every archive and `pyproject.toml` built here is `constructed` (L8, boundary
cases): a wheel or sdist holding only the members the check reads (the
metadata, LICENSE and a small stand-in lab-addon), in `tmp_path`. The real
`lab/core/pyproject.toml` and the real release-notes template are read as
they are.
"""

from __future__ import annotations

import hashlib
import io
import json
import re
import stat
import tarfile
import tomllib
import zipfile
from pathlib import Path
from typing import Any

import pytest
import yaml
from test_check_wiki import _load, gen

rc = _load("release_check")

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github" / "workflows" / "release.yml"
TEMPLATE = ROOT / ".github" / "release-notes.md"
PINNED = re.compile(r"[\w.-]+/[\w.-]+@[0-9a-f]{40}")

# The SHA-256 of the v0.1.0 wheel as published: the wheel's line in the
# release's own SHA256SUMS, checked against the downloaded wheel on
# 2026-11-04 (M16-43).
WHEEL_V010_SHA256 = "a3c3bd86f98600f26db4cb10f69486cca7e1a62d032d0fe35b09c53fcc9be639"

# The line the README gives (M13-10 copies it byte for byte) for v0.1.0,
# with the wheel's hash in the address (M16-43).
INSTALL_V010 = (
    "uv tool install --python 3.12 "
    "https://github.com/sandgraal/wowlab/releases/download/v0.1.0/"
    f"wowlab_core-0.1.0-py3-none-any.whl#sha256={WHEEL_V010_SHA256}"
)

# The distribution was `wowlab-core` when v0.1.0 was built, so that release's
# wheel is `wowlab_core-0.1.0-...`. It is `wowlab` since 2026-11-13 (M16-32):
# the line the script prints for a version names `wowlab-<version>-...`.
INSTALL_V010_RENAMED = INSTALL_V010.replace("/wowlab_core-0.1.0-", "/wowlab-0.1.0-")

# The SHA-256 of the v0.2.1 wheel as published: the wheel's line in the
# release's own SHA256SUMS, downloaded on 2026-11-13 (M16-32). It is also the
# hash in the release notes' install line, which the release workflow wrote.
WHEEL_V021_SHA256 = "b55b4ce6101e1018e6ecd05fe57ac59eb2005f2e019c5f8385e9507b89693ed5"

# The line the README gives for v0.2.1, copied byte for byte from the
# published release notes (M16-32): what `install_line` prints for 0.2.1.
INSTALL_V021 = (
    "uv tool install --python 3.12 "
    "https://github.com/sandgraal/wowlab/releases/download/v0.2.1/"
    f"wowlab-0.2.1-py3-none-any.whl#sha256={WHEEL_V021_SHA256}"
)

# The SHA-256 of the v0.3.0 wheel as published: the wheel's line in the
# release's own SHA256SUMS, downloaded on 2026-11-17 (M18-09). It is also the
# hash in the release notes' install line, which the release workflow wrote,
# and PyPI's sha256 for the same file.
WHEEL_V030_SHA256 = "cd4cabd31711918a43f5394355af4ddaeeadd593cdd0d792bc142e0ab89292e5"

# The line the README gives for v0.3.0, copied byte for byte from the
# published release notes (M18-09): what `install_line` prints for 0.3.0.
INSTALL_V030 = (
    "uv tool install --python 3.12 "
    "https://github.com/sandgraal/wowlab/releases/download/v0.3.0/"
    f"wowlab-0.3.0-py3-none-any.whl#sha256={WHEEL_V030_SHA256}"
)

# The SHA-256 of the v0.4.0 wheel as published: the wheel's line in the
# release's own SHA256SUMS, downloaded on 2026-11-29. It is also the hash in
# the release notes' install line, which the release workflow wrote, and
# PyPI's sha256 for the same file.
WHEEL_V040_SHA256 = "d0a892531aa7f1d5fe275da2df2219f530ec0641c98ab5cc224e86d1da929ba0"

# The line the README gives for v0.4.0, copied byte for byte from the
# published release notes: what `install_line` prints for 0.4.0.
INSTALL_V040 = (
    "uv tool install --python 3.12 "
    "https://github.com/sandgraal/wowlab/releases/download/v0.4.0/"
    f"wowlab-0.4.0-py3-none-any.whl#sha256={WHEEL_V040_SHA256}"
)

# The SHA-256 of the v0.5.0 wheel as published: the wheel's line in the
# release's own SHA256SUMS, downloaded on 2026-11-30. It is also the hash in
# the release notes' install line, which the release workflow wrote, and
# PyPI's sha256 for the same file.
WHEEL_V050_SHA256 = "c136c18d40876b54d9196fcd8531225e8e8349263f4ecd566eb208aa5c749421"

# The line the README gives for v0.5.0, copied byte for byte from the
# published release notes: what `install_line` prints for 0.5.0.
INSTALL_V050 = (
    "uv tool install --python 3.12 "
    "https://github.com/sandgraal/wowlab/releases/download/v0.5.0/"
    f"wowlab-0.5.0-py3-none-any.whl#sha256={WHEEL_V050_SHA256}"
)


# ─── the workflow ─────────────────────────────────────────────────────────────


def _workflow() -> dict[str, Any]:
    data = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


def _jobs() -> dict[str, Any]:
    jobs = _workflow()["jobs"]
    assert isinstance(jobs, dict)
    return jobs


def _steps() -> list[tuple[str, dict[str, Any]]]:
    return [(name, step) for name, job in _jobs().items() for step in job["steps"]]


def test_the_only_trigger_is_a_pushed_v_tag() -> None:
    data = _workflow()
    triggers = data.get("on", data.get(True))  # YAML 1.1 reads `on` as true
    assert triggers == {"push": {"tags": ["v*"]}}


def test_the_token_is_read_only_except_on_the_release_job() -> None:
    assert _workflow()["permissions"] == {"contents": "read"}
    jobs = _jobs()
    # M17-08 added the macOS app's build and smoke jobs, read-only like the
    # rest, and `app_release`, which attaches the app to the published release
    # (tests/packaging/test_macos_app.py grades the three). M17-09 added the
    # Windows app's three, the same way (tests/packaging/test_windows_app.py),
    # paused since 2026-11-24 but kept, permissions and all (WINDOWS_PAUSED).
    assert set(jobs) == {
        "version",
        "test",
        "build",
        "smoke",
        "release",
        "app",
        "app_smoke",
        "app_release",
        "windows_app",
        "windows_app_smoke",
        "windows_app_release",
        "pypi",
    }
    writer = {"contents": "write", "id-token": "write", "attestations": "write"}
    assert {n: j.get("permissions") for n, j in jobs.items()} == {
        "version": None,
        "test": None,
        "build": None,
        "smoke": None,
        "release": writer,
        "app": None,
        "app_smoke": None,
        "app_release": writer,
        "windows_app": None,
        "windows_app_smoke": None,
        "windows_app_release": writer,
        # M16-32: trusted publishing needs the OIDC token and nothing else.
        "pypi": {"id-token": "write"},
    }


def test_every_publish_waits_for_the_release_environment() -> None:
    jobs = _jobs()
    assert {n: j.get("environment") for n, j in jobs.items()} == {
        "version": None,
        "test": None,
        "build": None,
        "smoke": None,
        "release": "release",
        "app": None,
        "app_smoke": None,
        # The one exception, by owner decision (2026-11-12, M17-08): attaching
        # the macOS app runs on its own once `release` is published. It is
        # gated by `release` itself, which the owner approved for this `v*`
        # tag in the same run, and its write permissions are its own.
        "app_release": None,
        "windows_app": None,
        "windows_app_smoke": None,
        # M17-09: the Windows app is attached the same way.
        "windows_app_release": None,
        # M16-32: the PyPI upload waits for the owner's approval of the same
        # environment, and PyPI's trusted publisher is bound to it, so no job
        # outside it (the attach jobs hold `id-token: write`) can publish.
        "pypi": "release",
    }
    for name in ("app_release", "windows_app_release"):
        attach = jobs[name]
        assert "release" in attach["needs"]
        if name in WINDOWS_PAUSED:
            # Paused (M22-24): it never runs, whatever `release` did.
            assert attach["if"] is False
        else:
            assert "if" not in attach  # the implicit success(): only after `release` succeeded
        assert attach["permissions"] == {
            "contents": "write",
            "id-token": "write",
            "attestations": "write",
        }
    data = _workflow()
    assert data.get("on", data.get(True)) == {"push": {"tags": ["v*"]}}


# ─── Windows, paused ──────────────────────────────────────────────────────────
# ADR-0031 amendment of 2026-11-24 (owner decision; M22-24): a release builds
# no Windows app. The three Windows jobs stay in release.yml with `if: false`;
# resuming is deleting those three lines and emptying this set.
WINDOWS_PAUSED = frozenset({"windows_app", "windows_app_smoke", "windows_app_release"})


def test_the_windows_jobs_are_paused_and_no_other_job_is() -> None:
    jobs = _jobs()
    assert {n for n, j in jobs.items() if j.get("if") is False} == WINDOWS_PAUSED
    text = WORKFLOW.read_text(encoding="utf-8")
    assert text.count("\n    if: false\n") == len(WINDOWS_PAUSED)
    assert "PAUSED since 2026-11-24 (ADR-0031 amendment of 2026-11-24" in text
    # The actionlint ignore below would also let a constant `if` on a step
    # through, so no step carries an `if` at all (none did before the pause).
    assert [(job, step.get("name")) for job, step in _steps() if "if" in step] == []
    # actionlint calls a constant condition an error; the one ignore that
    # lets `if: false` through is scoped to release.yml and to that message.
    config = yaml.safe_load((ROOT / ".github" / "actionlint.yaml").read_text(encoding="utf-8"))
    assert config == {
        "paths": {
            ".github/workflows/release.yml": {
                "ignore": ['constant expression "false" in condition'],
            },
        },
    }


def test_the_release_notes_and_install_guide_say_windows_is_not_supported() -> None:
    notes = TEMPLATE.read_text(encoding="utf-8")
    assert "Windows is not supported for now" in notes
    assert "this release has no Windows app" in notes
    # No Windows zip is offered for this release, and none to verify.
    assert "windows-x64" not in notes
    assert "## The Windows app" not in notes
    install = (ROOT / "docs" / "INSTALL.md").read_text(encoding="utf-8")
    assert "**Windows is not supported for now**" in install
    assert "Releases after\nv0.3.0 come with no Windows app." in install


def _would_run(jobs: dict[str, Any]) -> set[str]:
    """The jobs a `v*` tag push runs when every job succeeds: a job with
    `if: false` never runs, and a job none of whose `needs` is skipped runs
    under the implicit success(). Any other `if` would need GitHub's
    expression engine, so it fails the test rather than being guessed."""
    ran: dict[str, bool] = {}

    def runs(name: str) -> bool:
        if name not in ran:
            job = jobs[name]
            condition = job.get("if", True)
            assert condition in (True, False), (name, condition)
            needs = job.get("needs", [])
            needs = [needs] if isinstance(needs, str) else needs
            ran[name] = bool(condition) and all(runs(n) for n in needs)
        return ran[name]

    return {name for name in jobs if runs(name)}


def test_a_release_run_builds_no_windows_asset() -> None:
    # The release's plan, worked out from release.yml as data: what a pushed
    # `v*` tag runs, with every job green (the repository has no other release
    # dry run; the attach job's own steps are run against a stand-in `gh` in
    # tests/packaging/test_macos_app.py, which leaves a release holding the
    # wheel, the sdist, SHA256SUMS and the macOS zip only).
    jobs = _jobs()
    running = _would_run(jobs)
    assert running == {
        "version",
        "test",
        "build",
        "smoke",
        "release",
        "app",
        "app_smoke",
        "app_release",
        "pypi",
    }
    assert not running & WINDOWS_PAUSED
    for name in running:
        job = jobs[name]
        assert "windows" not in str(job["runs-on"]), name
        for step in job["steps"]:
            uses = step.get("uses", "")
            if uses.startswith(("actions/upload-artifact@", "actions/download-artifact@")):
                assert step["with"]["name"] != "windows-app", name
            if uses.startswith("actions/attest-build-provenance@"):
                assert "windows" not in str(step["with"]), name
            # Nothing that runs names the Windows zip in a command; only
            # app_release's OTHER_ZIP env names it, to check a zip a past
            # release may hold.
            assert "windows-x64" not in step.get("run", ""), name
    assert {n for n in running if "windows-x64" in str(jobs[n].get("env", {}))} == {"app_release"}


def test_every_action_is_pinned_to_a_commit() -> None:
    uses = [step["uses"] for _, step in _steps() if "uses" in step]
    assert uses
    assert all(PINNED.fullmatch(u) for u in uses), uses
    for _, step in _steps():
        if step.get("uses", "").startswith("actions/checkout@"):
            assert step["with"]["persist-credentials"] is False
        if step.get("uses", "").startswith("astral-sh/setup-uv@"):
            # A cache written by another ref never reaches a release build.
            assert step["with"]["enable-cache"] is False


def test_no_secret_but_the_job_token_and_only_where_it_publishes() -> None:
    text = WORKFLOW.read_text(encoding="utf-8")
    assert "secrets." not in text
    holders = [
        (job, step.get("name"))
        for job, step in _steps()
        if any("github.token" in str(v) for v in step.get("env", {}).values())
    ]
    assert holders == [
        ("release", "Create the release"),
        # M17-08: reads the published SHA256SUMS, then uploads the app and the new sums.
        ("app_release", "The release's SHA256SUMS is one this job may write"),
        ("app_release", "Upload the app, unless the release has it"),
        ("app_release", "Upload SHA256SUMS with the zip's line"),
        # M17-09: the same three steps for the Windows app.
        ("windows_app_release", "The release's SHA256SUMS is one this job may write"),
        ("windows_app_release", "Upload the app, unless the release has it"),
        ("windows_app_release", "Upload SHA256SUMS with the zip's line"),
    ]
    for name, job in _jobs().items():
        assert "github.token" not in str(job.get("env", {})), name
    # M16-32: the PyPI job holds no token at all; PyPI trusts its OIDC token.
    assert not [h for h in holders if h[0] == "pypi"]


def test_no_expression_is_spliced_into_a_shell_script() -> None:
    # Tag names and job outputs reach `run` through `env`, never as `${{ }}`.
    for job, step in _steps():
        assert "${{" not in step.get("run", ""), (job, step.get("name"))


def test_the_release_job_runs_no_repository_code() -> None:
    release = _jobs()["release"]
    assert release["needs"] == ["version", "test", "build", "smoke"]
    assert "if" not in release  # the implicit success(): any failure publishes nothing
    uses = [s["uses"].split("@")[0] for s in release["steps"] if "uses" in s]
    assert uses == ["actions/download-artifact", "actions/attest-build-provenance"]
    runs = " ".join(s.get("run", "") for s in release["steps"])
    assert not re.search(r"\buv\b|\bpython3?\b|\bscripts/|\bgit\b|\bmake\b", runs)


def test_the_release_publishes_the_three_checked_files() -> None:
    release = _jobs()["release"]
    steps = release["steps"]
    create = next(s for s in steps if s.get("name") == "Create the release")
    run = create["run"]
    assert create["env"] == {"GH_TOKEN": "${{ github.token }}"}
    assert 'gh release create "$TAG"' in run
    assert "--verify-tag" in run
    assert "--notes-file release/notes.md" in run
    assert run.rstrip().endswith('"release/$WHEEL" "release/$SDIST" release/SHA256SUMS')
    assert 'if [ "$PRERELEASE" = "true" ]; then flags+=(--prerelease); fi' in run
    assert release["env"]["PRERELEASE"] == "${{ needs.version.outputs.prerelease }}"
    assert release["env"]["TAG"] == "${{ github.ref_name }}"


def test_the_version_check_gates_every_other_job() -> None:
    jobs = _jobs()
    version = jobs["version"]
    check = next(s for s in version["steps"] if s.get("id") == "check")
    assert check["env"] == {"TAG": "${{ github.ref_name }}"}
    assert 'scripts/release_check.py version --tag "$TAG" --output "$GITHUB_OUTPUT"' in " ".join(
        check["run"].split()
    )
    for name in ("test", "build"):
        assert jobs[name]["needs"] == "version", name
    assert jobs["smoke"]["needs"] == ["version", "build"]
    for name in jobs:
        if name in WINDOWS_PAUSED:
            # Paused (M22-24): `if: false` only ever skips; it gates nothing open.
            assert jobs[name]["if"] is False, name
        else:
            assert "if" not in jobs[name], name
    # The tagged commit is on main: a release is built from reviewed code only.
    runs = [s.get("run", "") for s in version["steps"]]
    assert 'git merge-base --is-ancestor "$GITHUB_SHA" origin/main' in runs
    checkout = next(s for s in version["steps"] if "uses" in s)
    assert checkout["with"]["fetch-depth"] == 0


HASHED = {
    "wheel_sha256": "${{ steps.hashes.outputs.wheel_sha256 }}",
    "sdist_sha256": "${{ steps.hashes.outputs.sdist_sha256 }}",
    "notes_sha256": "${{ steps.hashes.outputs.notes_sha256 }}",
}


def test_the_build_hashes_checks_sums_and_uploads_and_never_runs_the_wheel() -> None:
    build = _jobs()["build"]
    steps = build["steps"]
    runs = [" ".join(s.get("run", "").split()) for s in steps]
    order = [
        "uv build --package wowlab --no-sources --no-create-gitignore "
        "--build-constraints lab/core/build-constraints.txt --require-hashes "
        '--out-dir "$RUNNER_TEMP/dist"',
        'scripts/release_check.py notes --tag "$TAG" --version "$VERSION"',
        '--dir "$RUNNER_TEMP/dist" --out "$RUNNER_TEMP/notes.md"',
        'echo "wheel_sha256=$(sha256sum -- "$RUNNER_TEMP/dist/$WHEEL" | cut -d\' \' -f1)"',
        'scripts/release_check.py dist --dir "$RUNNER_TEMP/dist" --version "$VERSION"',
        'sha256sum -- "$WHEEL" "$SDIST" > SHA256SUMS',
    ]
    at = [next(i for i, r in enumerate(runs) if needle in r) for needle in order]
    assert at == sorted(at)
    # The hashes are job outputs, written by one step with an id.
    hashes = steps[at[3]]
    assert hashes["id"] == "hashes"
    for key in HASHED:
        assert f'echo "{key}=$(sha256sum -- ' in hashes["run"]
    assert '>> "$GITHUB_OUTPUT"' in hashes["run"]
    assert build["outputs"] == HASHED
    # The upload is the last step, and nothing in the job runs what was built.
    assert steps[-1]["uses"].startswith("actions/upload-artifact@")
    assert steps[-1]["with"]["path"] == "release/"
    joined = " ".join(runs)
    # `--package wowlab` names the project to build; any other `wowlab` would
    # run the command.
    assert not re.search(r"\buv tool\b|(?<!--package )\bwowlab\b|\bpip install\b", joined)


def _verifies_against_build_outputs(job: dict[str, Any]) -> dict[str, Any]:
    env = job["env"]
    assert env["WHEEL_SHA256"] == "${{ needs.build.outputs.wheel_sha256 }}"
    assert env["SDIST_SHA256"] == "${{ needs.build.outputs.sdist_sha256 }}"
    steps = job["steps"]
    assert steps[0]["uses"].startswith("actions/download-artifact@")
    verify = next(s for s in steps if s.get("name") == "The files are the ones the build hashed")
    run = verify["run"]
    expected = (
        'printf \'%s  %s\\n\' "$WHEEL_SHA256" "$WHEEL" "$SDIST_SHA256" "$SDIST" '
        '> "$RUNNER_TEMP/expected"'
    )
    assert expected in run
    assert 'sha256sum -c "$RUNNER_TEMP/expected"' in run
    # Not the artifact's own SHA256SUMS: it travels with the files it describes.
    assert "sha256sum -c SHA256SUMS" not in run
    assert steps.index(verify) == 1
    return verify


def test_the_smoke_job_checks_the_download_then_installs_and_runs_it() -> None:
    smoke = _jobs()["smoke"]
    _verifies_against_build_outputs(smoke)
    uses = [s["uses"].split("@")[0] for s in smoke["steps"] if "uses" in s]
    assert "actions/checkout" not in uses  # no repository code, only the wheel
    runs = " ".join(" ".join(s.get("run", "").split()) for s in smoke["steps"])
    assert 'uv tool install --python "$PYTHON_VERSION" "release/$WHEEL"' in runs
    assert '"$UV_TOOL_BIN_DIR/wowlab" --version)" = "wowlab $VERSION"' in runs
    assert '"$UV_TOOL_BIN_DIR/wowlab" doctor --offline --json' in runs
    # M13-14: the installed wheel finds its bundled lab-addon, read-only.
    bundle = next(s for s in smoke["steps"] if "find_source()" in s.get("run", ""))
    assert smoke["steps"].index(bundle) == len(smoke["steps"]) - 1
    assert "*/site-packages/wowlab_core/_addon/WowLab) ;;" in bundle["run"]
    assert not re.search(r"\binstall\(|\bremove\(|guard|addon install", bundle["run"])


def test_the_release_job_attests_the_checked_files_before_it_publishes() -> None:
    # M16-43: provenance for exactly the wheel and the sdist, made after the
    # download is checked against the build's hashes and before anything is
    # published, so a failed attestation publishes nothing.
    steps = _jobs()["release"]["steps"]
    names = [s.get("name") for s in steps]
    attest = next(s for s in steps if s.get("uses", "").startswith("actions/attest-build"))
    at = steps.index(attest)
    assert names.index("The files are the ones the build hashed") < at
    assert at < names.index("Create the release")
    assert attest["with"] == {
        "subject-path": (
            "release/${{ needs.version.outputs.wheel }}\n"
            "release/${{ needs.version.outputs.sdist }}\n"
        )
    }
    assert "env" not in attest


def test_the_release_job_checks_the_download_against_the_build_outputs() -> None:
    release = _jobs()["release"]
    verify = _verifies_against_build_outputs(release)
    assert release["env"]["NOTES_SHA256"] == "${{ needs.build.outputs.notes_sha256 }}"
    assert 'sha256sum -c "$RUNNER_TEMP/expected-notes"' in verify["run"]
    assert 'cmp "$RUNNER_TEMP/expected" SHA256SUMS' in verify["run"]


# ─── PyPI (M16-32) ───────────────────────────────────────────────────────────

PYPI_PUBLISH = re.compile(r"pypa/gh-action-pypi-publish@[0-9a-f]{40}")


def test_the_pypi_job_runs_after_the_release_in_the_release_environment() -> None:
    # ADR-0031, amendment of 2026-10-21: the same wheel, published by this
    # workflow through trusted publishing. Only after the GitHub Release is
    # out (`needs: release`, the implicit success()), only in the `release`
    # environment the owner approves and PyPI's trusted publisher names, and
    # with the OIDC token as its one permission.
    pypi = _jobs()["pypi"]
    assert pypi["needs"] == ["version", "build", "release"]
    assert "if" not in pypi
    assert pypi["environment"] == "release"
    assert pypi["permissions"] == {"id-token": "write"}
    assert pypi["runs-on"] == "ubuntu-latest"  # the publishing action is Linux-only
    assert pypi["env"] == {
        "WHEEL": "${{ needs.version.outputs.wheel }}",
        "SDIST": "${{ needs.version.outputs.sdist }}",
        "WHEEL_SHA256": "${{ needs.build.outputs.wheel_sha256 }}",
        "SDIST_SHA256": "${{ needs.build.outputs.sdist_sha256 }}",
    }
    data = _workflow()
    assert data.get("on", data.get(True)) == {"push": {"tags": ["v*"]}}


def test_the_pypi_job_publishes_exactly_the_checked_files_with_no_secret() -> None:
    pypi = _jobs()["pypi"]
    steps = pypi["steps"]
    verify = _verifies_against_build_outputs(pypi)
    run = verify["run"]
    # Only the two checked files reach dist/, the folder the action uploads
    # whole, and they are checked again there.
    assert 'cp -- "release/$WHEEL" "release/$SDIST" dist/' in run
    assert (
        run.index("cp -- ")
        < run.index("cd dist")
        < run.rindex('sha256sum -c "$RUNNER_TEMP/expected"')
    )
    assert 'test "$(find . -mindepth 1 | wc -l)" -eq 2' in run
    uses = [s["uses"] for s in steps if "uses" in s]
    assert [u.split("@")[0] for u in uses] == [
        "actions/download-artifact",
        "pypa/gh-action-pypi-publish",
    ]
    publish = steps[-1]
    assert PYPI_PUBLISH.fullmatch(publish["uses"])
    assert steps.index(verify) < steps.index(publish)
    # Trusted publishing: no user, no password, no other index, no token.
    assert publish["with"] == {"packages-dir": "dist/", "print-hash": True}
    assert "env" not in publish
    assert "secrets." not in str(pypi)
    assert "token" not in str(pypi.get("env", {})).lower()
    for step in steps:
        assert "token" not in str(step.get("env", {})).lower(), step.get("name")
    # No repository code: no checkout, no uv, no Python, no scripts.
    runs = " ".join(s.get("run", "") for s in steps)
    assert not re.search(r"\buv\b|\bpython3?\b|\bscripts/|\bgit\b|\bmake\b|\bgh\b", runs)


def test_the_release_tag_rulesets() -> None:
    rulesets = ROOT / ".github" / "rulesets"
    create = json.loads((rulesets / "release-tags-create.json").read_text("utf-8"))
    immutable = json.loads((rulesets / "release-tags-immutable.json").read_text("utf-8"))
    for ruleset, name in ((create, "release-tags-create"), (immutable, "release-tags-immutable")):
        assert ruleset["name"] == name
        assert ruleset["target"] == "tag"
        assert ruleset["enforcement"] == "active"
        assert ruleset["conditions"] == {"ref_name": {"include": ["refs/tags/v*"], "exclude": []}}
    assert create["rules"] == [{"type": "creation"}]
    assert create["bypass_actors"] == [
        {"actor_id": 5, "actor_type": "RepositoryRole", "bypass_mode": "always"}
    ]
    assert immutable["rules"] == [
        {"type": "update"},
        {"type": "deletion"},
        {"type": "non_fast_forward"},
    ]
    assert immutable["bypass_actors"] == []


def test_bootstrap_applies_the_rulesets_and_the_release_environment() -> None:
    text = (ROOT / "scripts" / "bootstrap-github.sh").read_text(encoding="utf-8")
    assert "for name in main release-tags-create release-tags-immutable; do" in text
    assert 'gh api -X PUT "repos/$REPO/environments/release"' in text
    assert '"reviewers":[{"type":"User","id":$owner_id}]' in text
    assert '"custom_branch_policies":true' in text
    assert "-f name='v*' -f type=tag" in text
    # Immutable releases stay off: the macOS app is attached after publishing
    # (owner decision 2026-11-12, M17-08). The script reports, never enables.
    assert "immutable-releases" in text
    assert not re.search(r"-X\s+PUT\s+\S*immutable-releases", text)


def test_the_release_environment_allows_no_admin_bypass() -> None:
    # can_admins_bypass defaults to true: an admin could start the release job unapproved.
    text = (ROOT / "scripts" / "bootstrap-github.sh").read_text(encoding="utf-8")
    body = re.search(r'environments/release" --silent --input - <<JSON\n(.*?)\nJSON\n', text, re.S)
    assert body is not None
    env = json.loads(body.group(1).replace("$owner_id", "1"))
    assert env["can_admins_bypass"] is False
    assert env["reviewers"] == [{"type": "User", "id": 1}]


def test_the_build_backend_is_pinned_with_hashes() -> None:
    text = (ROOT / "lab" / "core" / "build-constraints.txt").read_text(encoding="utf-8")
    lines = [line for line in text.splitlines() if line and not line.startswith("#")]
    # One requirement per block: its first line starts at column 0, its hashes are indented.
    reqs = re.split(r"\n(?=\S)", "\n".join(lines))
    pinned = {b.split("==")[0]: b for b in reqs}
    assert "hatchling" in pinned
    for name, block in pinned.items():
        assert re.match(rf"{re.escape(name)}==[\w.]+ \\\n", block), block
        assert re.search(r"--hash=sha256:[0-9a-f]{64}", block), block
    backend = tomllib.loads((ROOT / "lab" / "core" / "pyproject.toml").read_text("utf-8"))
    assert backend["build-system"]["requires"] == ["hatchling"]


def test_the_notes_template_has_a_section_for_json_model_changes() -> None:
    text = TEMPLATE.read_text(encoding="utf-8")
    assert "\n## Changes to `--json` output\n" in text
    assert "ADR-0031" in text
    assert "{{INSTALL}}" in text
    assert "sha256sum -c SHA256SUMS" in text
    # M16-43: the attestation check names the release workflow and the tag,
    # and the checked file, not the address, is what gets installed.
    assert (
        "gh attestation verify wowlab-{{VERSION}}-py3-none-any.whl --repo sandgraal/wowlab "
        "--signer-workflow sandgraal/wowlab/.github/workflows/release.yml "
        "--source-ref refs/tags/{{TAG}}"
    ) in text
    assert "`uv tool install --python 3.12 ./wowlab-{{VERSION}}-py3-none-any.whl`" in text


# ─── scripts/release_check.py ─────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("version", "prerelease"),
    [
        ("0.1.0", False),
        ("1.0", False),
        ("1.0.0.post1", False),
        ("0.2.0a1", True),
        ("0.2.0b3", True),
        ("0.2.0rc1", True),
        ("0.3.0.dev2", True),
        ("0.2.0rc1.post1.dev0", True),
    ],
)
def test_a_canonical_version_is_accepted_and_its_kind_named(version: str, prerelease: bool) -> None:
    assert rc.parse_version(version) == rc.Release(version=version, prerelease=prerelease)


@pytest.mark.parametrize(
    "version",
    [
        "0.2.0-rc1",
        "0.2.0RC1",
        "0.2.0rc",
        "0.2.0c1",
        "0.2.0.rc1",
        "01.0",
        "1.00",
        "1!1.0",
        "0.1.0+local",
        "v0.1.0",
        " 0.1.0",
        "0.1.0\n",
        "0.1.0.post",
        "",
    ],
)
def test_constructed_a_version_not_in_canonical_form_is_refused(version: str) -> None:
    with pytest.raises(rc.ReleaseError, match="canonical PEP 440"):
        rc.parse_version(version)


def test_the_regex_agrees_with_packaging() -> None:
    packaging_version = pytest.importorskip("packaging.version")
    candidates = [
        "0.1.0",
        "1.0",
        "0.2.0rc1",
        "0.2.0-rc1",
        "0.2.0c1",
        "0.3.0.dev2",
        "1.0.0.post1",
        "1.0.0-1",
        "01.0",
        "1!1.0",
        "0.1.0+local",
        "0.2.0alpha1",
    ]
    for v in candidates:
        parsed = packaging_version.Version(v)
        canonical = str(parsed) == v and parsed.epoch == 0 and parsed.local is None
        try:
            release = rc.parse_version(v)
        except rc.ReleaseError:
            assert not canonical, v
        else:
            assert canonical, v
            assert release.prerelease == parsed.is_prerelease, v


def _pyproject(tmp_path: Path, version: str, name: str = "wowlab") -> Path:
    path = tmp_path / "pyproject.toml"
    path.write_text(f'[project]\nname = "{name}"\nversion = "{version}"\n', encoding="utf-8")
    return path


def test_the_tag_for_the_real_package_version() -> None:
    version = rc.project_version(rc.PYPROJECT)
    release = rc.check_tag(f"v{version}")
    assert release.version == version
    assert release.wheel == f"wowlab-{version}-py3-none-any.whl"
    assert release.sdist == f"wowlab-{version}.tar.gz"


@pytest.mark.parametrize(
    "tag", ["0.1.0", "v0.1", "v0.1.0.0", "V0.1.0", "v0.1.0 ", "v0.1.0-rc1", "v00.1.0", "v0.1.1"]
)
def test_constructed_a_tag_that_is_not_v_plus_the_version_publishes_nothing(
    tmp_path: Path, tag: str
) -> None:
    pyproject = _pyproject(tmp_path, "0.1.0")
    out = tmp_path / "out"
    with pytest.raises(rc.ReleaseError, match="nothing is published"):
        rc.check_tag(tag, pyproject)
    code = rc.main(["version", "--tag", tag, "--pyproject", str(pyproject), "--output", str(out)])
    assert code == 1
    assert not out.exists()


def test_constructed_a_matching_tag_writes_the_job_outputs(tmp_path: Path) -> None:
    out = tmp_path / "github_output"
    out.write_text("earlier=1\n", encoding="utf-8")
    pyproject = _pyproject(tmp_path, "0.2.0rc1")
    code = rc.main(
        ["version", "--tag", "v0.2.0rc1", "--pyproject", str(pyproject), "--output", str(out)]
    )
    assert code == 0
    assert out.read_text(encoding="utf-8") == (
        "earlier=1\n"
        "version=0.2.0rc1\n"
        "prerelease=true\n"
        "wheel=wowlab-0.2.0rc1-py3-none-any.whl\n"
        "sdist=wowlab-0.2.0rc1.tar.gz\n"
    )


def test_constructed_a_non_canonical_or_foreign_pyproject_fails(tmp_path: Path) -> None:
    with pytest.raises(rc.ReleaseError, match="canonical PEP 440"):
        rc.check_tag("v0.2.0-rc1", _pyproject(tmp_path, "0.2.0-rc1"))
    with pytest.raises(rc.ReleaseError, match="does not declare the project wowlab"):
        rc.check_tag("v0.1.0", _pyproject(tmp_path, "0.1.0", name="other"))
    dynamic = tmp_path / "dynamic.toml"
    dynamic.write_text('[project]\nname = "wowlab"\ndynamic = ["version"]\n', "utf-8")
    with pytest.raises(rc.ReleaseError, match=r"no static project\.version"):
        rc.check_tag("v0.1.0", dynamic)


LICENSE_TEXT = b"Apache License\nVersion 2.0 (constructed stand-in)\n"


def _metadata(name: str, version: str, license_file: str | None = "LICENSE") -> bytes:
    lines = f"Metadata-Version: 2.4\nName: {name}\nVersion: {version}\n"
    if license_file is not None:
        lines += f"License-File: {license_file}\n"
    return f"{lines}\nbody\n".encode()


# A stand-in lab-addon (constructed): the TOC's contract line, a comment, a
# directive, a blank line and two listed files, CRLF on one line.
ADDON: dict[str, bytes | None] = {
    "WowLab.toc": (
        b"## Interface: @WOWLAB_INTERFACE@\n## Title: WowLab\n\n# constructed\n"
        b"Core.lua\r\nGear.lua\n"
    ),
    "Core.lua": b"-- constructed\n",
    "Gear.lua": b"-- constructed\n",
}
"""Name to bytes; None stands for a symlink to `Core.lua`."""


def _without(name: str) -> dict[str, bytes | None]:
    return {k: v for k, v in ADDON.items() if k != name}


def _dist(
    tmp_path: Path,
    version: str = "0.1.0",
    wheel_version: str | None = None,
    sdist_version: str | None = None,
    license_file: str | None = "LICENSE",
    wheel_license: bytes | None = LICENSE_TEXT,
    sdist_license: bytes | None = LICENSE_TEXT,
    sdist_extra: tuple[str, ...] = (),
    wheel_addon: dict[str, bytes | None] = ADDON,
    sdist_addon: dict[str, bytes | None] = ADDON,
    sdist_addon_dir: bool = False,
) -> Path:
    dist = tmp_path / "dist"
    dist.mkdir()
    info = f"wowlab-{version}.dist-info"
    with zipfile.ZipFile(dist / f"wowlab-{version}-py3-none-any.whl", "w") as whl:
        whl.writestr(
            f"{info}/METADATA",
            _metadata("wowlab", wheel_version or version, license_file),
        )
        if wheel_license is not None:
            whl.writestr(f"{info}/licenses/LICENSE", wheel_license)
        for name, data in wheel_addon.items():
            entry = zipfile.ZipInfo(f"wowlab_core/_addon/WowLab/{name}")
            if data is None:  # a symlink entry, as zip records one
                entry.external_attr = (stat.S_IFLNK | 0o777) << 16
                whl.writestr(entry, b"Core.lua")
            else:
                entry.external_attr = (stat.S_IFREG | 0o644) << 16
                whl.writestr(entry, data)
    members: dict[str, bytes | None] = {"PKG-INFO": _metadata("wowlab", sdist_version or version)}
    if sdist_license is not None:
        members["LICENSE"] = sdist_license
    members.update(dict.fromkeys(sdist_extra, b""))
    members.update({f"src/wowlab_core/_addon/WowLab/{n}": d for n, d in sdist_addon.items()})
    with tarfile.open(dist / f"wowlab-{version}.tar.gz", "w:gz") as sdist:
        if sdist_addon_dir:
            folder = tarfile.TarInfo(f"wowlab-{version}/src/wowlab_core/_addon/WowLab")
            folder.type = tarfile.DIRTYPE
            sdist.addfile(folder)
        for name, data in members.items():
            member = tarfile.TarInfo(f"wowlab-{version}/{name}")
            if data is None:
                member.type = tarfile.SYMTYPE
                member.linkname = "Core.lua"
                sdist.addfile(member)
            else:
                member.size = len(data)
                sdist.addfile(member, io.BytesIO(data))
    return dist


def test_constructed_the_wheel_and_sdist_of_the_version_pass(tmp_path: Path) -> None:
    dist = _dist(tmp_path)
    assert rc.check_dist(dist, "0.1.0") == rc.Release("0.1.0", prerelease=False)
    assert rc.main(["dist", "--dir", str(dist), "--version", "0.1.0"]) == 0


def test_constructed_a_stray_or_missing_file_fails(tmp_path: Path) -> None:
    dist = _dist(tmp_path)
    (dist / "wowlab-0.0.9-py3-none-any.whl").write_bytes(b"")
    with pytest.raises(rc.ReleaseError, match="holds"):
        rc.check_dist(dist, "0.1.0")
    (dist / "wowlab-0.0.9-py3-none-any.whl").unlink()
    (dist / "wowlab-0.1.0.tar.gz").unlink()
    with pytest.raises(rc.ReleaseError, match="holds"):
        rc.check_dist(dist, "0.1.0")


@pytest.mark.parametrize(("wheel", "sdist"), [("0.1.1", None), (None, "0.1.0rc1")])
def test_constructed_metadata_naming_another_version_fails(
    tmp_path: Path, wheel: str | None, sdist: str | None
) -> None:
    dist = _dist(tmp_path, wheel_version=wheel, sdist_version=sdist)
    with pytest.raises(rc.ReleaseError, match="states"):
        rc.check_dist(dist, "0.1.0")
    assert rc.main(["dist", "--dir", str(dist), "--version", "0.1.0"]) == 1


@pytest.mark.parametrize(
    ("kwargs", "match"),
    [
        ({"license_file": None}, r"License-File \[\], not \['LICENSE'\]"),
        ({"license_file": "COPYING"}, r"License-File \['COPYING'\]"),
        ({"wheel_license": None}, "has no wowlab-0.1.0.dist-info/licenses/LICENSE"),
        ({"sdist_license": None}, "has no wowlab-0.1.0/LICENSE"),
        ({"sdist_license": b"another text\n"}, "do not carry the same LICENSE"),
        ({"wheel_license": b"\n", "sdist_license": b"\n"}, "do not carry the same LICENSE"),
        ({"sdist_extra": ("tests/test_cli.py",)}, "holds the test suite"),
    ],
)
def test_constructed_a_missing_or_different_license_or_a_test_suite_fails(
    tmp_path: Path, kwargs: dict[str, Any], match: str
) -> None:
    dist = _dist(tmp_path, **kwargs)
    with pytest.raises(rc.ReleaseError, match=match):
        rc.check_dist(dist, "0.1.0")


_TOC = ADDON["WowLab.toc"]
assert _TOC is not None


@pytest.mark.parametrize(
    ("kwargs", "match"),
    [
        ({"wheel_addon": _without("WowLab.toc")}, "has no wowlab_core/_addon/WowLab/WowLab.toc"),
        (
            {"sdist_addon": _without("WowLab.toc")},
            "has no wowlab-0.1.0/src/wowlab_core/_addon/WowLab/WowLab.toc",
        ),
        ({"wheel_addon": _without("Gear.lua")}, r"py3-none-any\.whl holds .* not "),
        ({"sdist_addon": _without("Gear.lua")}, r"tar\.gz holds .* not "),
        ({"wheel_addon": {**ADDON, "Core.lua.bak": b""}}, r"py3-none-any\.whl holds .* not "),
        ({"sdist_addon": {**ADDON, "README.md": b""}}, r"tar\.gz holds .* not "),
        ({"wheel_addon": {**ADDON, "Core.lua": None}}, "Core.lua is not a plain file"),
        ({"sdist_addon": {**ADDON, "Core.lua": None}}, "Core.lua is not a plain file"),
        ({"sdist_addon_dir": True}, "_addon/WowLab is not a plain file"),
        (
            {"wheel_addon": {**ADDON, "WowLab.toc": _TOC.replace(b"@WOWLAB_INTERFACE@", b"1")}},
            "holds the line '## Interface: @WOWLAB_INTERFACE@' 0 times",
        ),
        (
            {"sdist_addon": {**ADDON, "WowLab.toc": _TOC + b"## Interface: @WOWLAB_INTERFACE@\n"}},
            "2 times, not once",
        ),
        (
            {"wheel_addon": {**ADDON, "WowLab.toc": _TOC + b"sub/Extra.lua\n"}},
            "lists 'sub/Extra.lua', not a .lua file in its own folder",
        ),
        (
            {"wheel_addon": {"WowLab.toc": b"## Interface: @WOWLAB_INTERFACE@\n"}},
            r"lists \[\], not one or more",
        ),
        (
            {"sdist_addon": {**ADDON, "Gear.lua": b"-- another text\n"}},
            "do not carry the same lab-addon",
        ),
    ],
    ids=[
        "wheel-no-toc",
        "sdist-no-toc",
        "wheel-listed-lua-missing",
        "sdist-listed-lua-missing",
        "wheel-extra-file",
        "sdist-extra-file",
        "wheel-link",
        "sdist-link",
        "sdist-folder-entry",
        "no-interface-line",
        "interface-line-twice",
        "listed-path-in-a-subfolder",
        "nothing-listed",
        "wheel-and-sdist-differ",
    ],
)
def test_constructed_a_lab_addon_that_is_not_exactly_the_toc_and_its_lua_fails(
    tmp_path: Path, kwargs: dict[str, Any], match: str
) -> None:
    """M13-14: both files carry exactly the TOC and the `.lua` it lists, as
    plain files with the same bytes (security finding 2 on PR #182: the
    build copies untracked files and turns links into files)."""
    dist = _dist(tmp_path, **kwargs)
    with pytest.raises(rc.ReleaseError, match=match):
        rc.check_dist(dist, "0.1.0")
    assert rc.main(["dist", "--dir", str(dist), "--version", "0.1.0"]) == 1


def test_the_lab_addon_toc_lists_what_the_repository_ships() -> None:
    """The check's TOC reading agrees with the real lab-addon folder."""
    folder = ROOT / "lab" / "addon" / "WowLab"
    listed = rc.addon_listed((folder / "WowLab.toc").read_bytes(), "WowLab.toc")
    assert sorted(listed) == sorted(p.name for p in folder.glob("*.lua"))


def test_the_sdist_takes_the_repository_license_and_leaves_the_tests_out() -> None:
    hatch = tomllib.loads((ROOT / "lab" / "core" / "pyproject.toml").read_text("utf-8"))
    sdist = hatch["tool"]["hatch"]["build"]["targets"]["sdist"]
    assert sdist["exclude"] == ["/tests"]
    assert sdist["only-include"] == ["src", "pyproject.toml", "build-constraints.txt"]
    assert sdist["force-include"] == {
        "../../LICENSE": "LICENSE",
        "../addon/WowLab": "src/wowlab_core/_addon/WowLab",
    }
    assert (ROOT / "LICENSE").read_text("utf-8").lstrip().startswith("Apache License")


def test_the_install_line_the_readme_gives() -> None:
    release = rc.parse_version("0.1.0")
    assert rc.install_line("sandgraal/wowlab", release, WHEEL_V010_SHA256) == INSTALL_V010_RENAMED
    with pytest.raises(rc.ReleaseError, match="OWNER/NAME"):
        rc.install_line("sandgraal/wowlab; rm -rf ~", release, WHEEL_V010_SHA256)


@pytest.mark.parametrize(
    "digest",
    ["", "A3C3" + WHEEL_V010_SHA256[4:], WHEEL_V010_SHA256[:-1], WHEEL_V010_SHA256 + " x"],
    ids=["constructed-empty", "constructed-upper", "constructed-short", "constructed-trailing"],
)
def test_constructed_the_install_line_takes_only_a_lowercase_sha256(digest: str) -> None:
    with pytest.raises(rc.ReleaseError, match="SHA-256"):
        rc.install_line("sandgraal/wowlab", rc.parse_version("0.1.0"), digest)


def _constructed_dist(tmp_path: Path, version: str) -> tuple[Path, str]:
    """A dist folder holding a constructed stand-in for the wheel; its hash."""
    dist = tmp_path / "dist"
    dist.mkdir()
    wheel = dist / rc.parse_version(version).wheel
    wheel.write_bytes(b"constructed: not a wheel, only bytes to hash\n")
    return dist, hashlib.sha256(wheel.read_bytes()).hexdigest()


def test_the_real_template_renders_with_the_install_line(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    dist, digest = _constructed_dist(tmp_path, "0.1.0")
    out = tmp_path / "notes.md"
    code = rc.main(
        [
            "notes",
            "--tag",
            "v0.1.0",
            "--version",
            "0.1.0",
            "--repository",
            "sandgraal/wowlab",
            "--template",
            str(TEMPLATE),
            "--dir",
            str(dist),
            "--out",
            str(out),
        ]
    )
    assert code == 0
    # The hash in the line is the one of the file in --dir, read by the script.
    line = rc.install_line("sandgraal/wowlab", rc.parse_version("0.1.0"), digest)
    assert line == INSTALL_V010_RENAMED.replace(WHEEL_V010_SHA256, digest)
    text = out.read_text(encoding="utf-8")
    assert f"\n{line}\n" in text
    assert capsys.readouterr().out == f"{line}\n"
    assert "{{" not in text
    assert "\n## Changes to `--json` output\n" in text


def test_constructed_an_unknown_placeholder_or_a_wrong_tag_fails(tmp_path: Path) -> None:
    release = rc.parse_version("0.1.0")
    with pytest.raises(rc.ReleaseError, match=r"\{\{DATE\}\}"):
        rc.render_notes("{{VERSION}} {{DATE}}", "sandgraal/wowlab", release, WHEEL_V010_SHA256)
    dist, _ = _constructed_dist(tmp_path, "0.1.0")
    out = tmp_path / "notes.md"
    args = ["notes", "--tag", "v0.1.1", "--version", "0.1.0", "--repository", "sandgraal/wowlab"]
    rest = ["--template", str(TEMPLATE), "--dir", str(dist), "--out", str(out)]
    assert rc.main([*args, *rest]) == 1
    assert not out.exists()


def test_constructed_notes_fail_when_the_wheel_is_not_in_dir(tmp_path: Path) -> None:
    out = tmp_path / "notes.md"
    args = ["notes", "--tag", "v0.1.0", "--version", "0.1.0", "--repository", "sandgraal/wowlab"]
    rest = ["--template", str(TEMPLATE), "--dir", str(tmp_path), "--out", str(out)]
    assert rc.main([*args, *rest]) == 1
    assert not out.exists()


# ─── the notes' `--json` model list (M13-47, folds the M13-11 review probe) ───
#
# The notes' `--json` paragraph lists every model a command's help names
# (`gen_command_reference.json_models`, the command reference's rule).
# ADR-0031 measures later releases' "Changes to `--json` output" against it,
# so a PR that adds a `--json` model fails here until it adds the name. A
# help name `module.Name` counts as listed when `Name` or `module.Name` is.
# The real notes and the real Click tree are read as they are; the
# `constructed` cases mutate a copy in memory, never the file.

_JSON_PARAGRAPH = "**`--json`.**"
# A code span holding exactly one name by the generator's own rule
# (`_MODEL_NAME`: digits allowed, an optional `module.` prefix), so any name
# `json_models` can report can also be read from the notes.
_BACKTICKED = re.compile(rf"`({gen._MODEL_NAME.pattern})`")


def _listed(text: str) -> set[str]:
    """The backticked names in the notes' `--json` paragraph."""
    assert _JSON_PARAGRAPH in text, "the notes have no `--json` paragraph"
    paragraph = text.split(_JSON_PARAGRAPH, 1)[1].split("\n## ", 1)[0]
    return set(_BACKTICKED.findall(paragraph))


def _named_by_help() -> dict[str, list[str]]:
    """Each leaf command's full name, and the models its help names."""
    return {name: gen.json_models(cmd) for name, cmd in gen.iter_leaves(gen.root_command())}


def _missing(named: dict[str, list[str]], listed: set[str]) -> list[str]:
    """`command: Model` for each model a help names that the notes leave out."""
    return sorted(
        f"{command}: {model}"
        for command, models in named.items()
        for model in models
        if model not in listed and model.rsplit(".", 1)[-1] not in listed
    )


def _unknown(named: dict[str, list[str]], listed: set[str]) -> list[str]:
    """Each name the notes list that no command's help names."""
    known = {
        form
        for models in named.values()
        for model in models
        for form in (model, model.rsplit(".", 1)[-1])
    }
    return sorted(listed - known)


def test_the_notes_list_every_json_model_the_help_names() -> None:
    named = _named_by_help()
    listed = _listed(TEMPLATE.read_text(encoding="utf-8"))
    # Positive control: the paragraph was found and the tree was walked.
    assert len(listed) >= 30
    assert "DoctorReport" in named["wowlab doctor"]
    assert "DoctorReport" in listed
    assert _missing(named, listed) == []


def test_every_model_the_notes_list_is_one_the_help_names() -> None:
    assert _unknown(_named_by_help(), _listed(TEMPLATE.read_text(encoding="utf-8"))) == []


def test_constructed_a_model_dropped_from_the_notes_fails() -> None:
    """Mutation: the real notes with `BindsCoachReport` (M13-08) cut out."""
    text = TEMPLATE.read_text(encoding="utf-8")
    assert "`BindsCoachReport`, " in text
    mutated = text.replace("`BindsCoachReport`, ", "", 1)
    named = _named_by_help()
    commands = sorted(c for c, models in named.items() if "BindsCoachReport" in models)
    assert commands
    assert _missing(named, _listed(mutated)) == [f"{c}: BindsCoachReport" for c in commands]


def test_constructed_a_new_help_model_not_in_the_notes_fails() -> None:
    """Mutation: an invented command whose help names invented models."""
    named = {**_named_by_help(), "wowlab invented": ["InventedReport", "snapshot.InventedManifest"]}
    listed = _listed(TEMPLATE.read_text(encoding="utf-8"))
    assert _missing(named, listed) == [
        "wowlab invented: InventedReport",
        "wowlab invented: snapshot.InventedManifest",
    ]
    # Listing the last part of a dotted name is enough.
    assert _missing(named, listed | {"InventedReport", "InventedManifest"}) == []


def test_constructed_a_name_the_help_no_longer_names_fails() -> None:
    """Mutation: the real notes with an invented, retired model added."""
    text = TEMPLATE.read_text(encoding="utf-8")
    mutated = text.replace(_JSON_PARAGRAPH, f"{_JSON_PARAGRAPH} (`RetiredReport`)", 1)
    assert _unknown(_named_by_help(), _listed(mutated)) == ["RetiredReport"]
