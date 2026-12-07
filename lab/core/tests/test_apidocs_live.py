"""The client's API documentation on the owner's install, by hand (M25-22;
ADR-0033 layer c). Never run in CI (ADR-0012):

    WOWLAB_WOW_ROOT=<the install> uv run pytest -m live lab/core/tests/test_apidocs_live.py -s

Reads the documentation the derived fixture
(`fixtures/macos-71309/derived/api-docs.json`) records, through the root's
name hashes, and compares what it finds; skipped when the install has
patched past that build. A newer build is still read, and its counts are
printed, so the owner sees whether the documentation stays readable. Reads
only (L1).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest

from wowlab_core import apidocs, casc

sys.path.insert(0, str(Path(__file__).resolve().parent))

from _live_install import live_install, live_source

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "macos-71309" / "derived"
FACTS: dict[str, Any] = json.loads((FIXTURE / "api-docs.json").read_text(encoding="utf-8"))


@pytest.mark.live
def test_the_documentation_is_read_as_recorded() -> None:
    source = live_source(FACTS, "API documentation")
    for row in FACTS["named"]:
        assert source.root.find_named(row["path"]) == row["fdids"]
    docs = apidocs.read_api_docs(source)
    assert docs.files == FACTS["files_listed"]
    assert len(docs.unread) == FACTS["files_unread"]
    assert len(docs.namespaces) == FACTS["namespaces"]
    assert docs.functions == FACTS["functions"]
    for namespace, names in FACTS["sample"].items():
        assert set(names) <= docs.namespaces[namespace]


@pytest.mark.live
def test_the_current_build_documentation_is_readable() -> None:
    """Whatever build the install is at now: the check is left out when
    this fails, so the owner learns of it here first."""
    source = casc.open_source(live_install(FACTS, "API documentation"), FACTS["flavor"])
    docs = apidocs.read_api_docs(source)
    print(
        f"{docs.version}: {docs.files} files, {len(docs.unread)} unread, "
        f"{len(docs.namespaces)} namespaces, {docs.functions} functions"
    )
    assert docs.namespaces and len(docs.unread) < docs.files
