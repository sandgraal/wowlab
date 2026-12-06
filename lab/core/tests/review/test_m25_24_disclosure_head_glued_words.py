# Probe from review of m25/24-addon-source-github; reproduces the disclosure head printing "wowlab's onlynetwork traffic" (a lost space).
"""The disclosure head (ADR-0031) is printed on the first run and copied
into docs/INSTALL.md between the network markers. M25-24 changed "six" to
"seven" in `disclosure.HEAD` and dropped the space at the end of the first
string piece, so the two implicit-concatenated pieces glue into
"onlynetwork". The drift test passes because INSTALL.md is regenerated from
the same text.

Positive control: README.md, which follows the latest release (M21-01) and
still carries the pre-M25-24 head, reads "only network traffic".
"""

from __future__ import annotations

from pathlib import Path

from wowlab_core import disclosure

REPO = Path(__file__).resolve().parents[4]
PHRASE = "wowlab's only network traffic"


def test_positive_control_the_release_readme_has_the_phrase() -> None:
    assert PHRASE in (REPO / "README.md").read_text(encoding="utf-8")


def test_the_head_keeps_the_space_between_only_and_network() -> None:
    assert "onlynetwork" not in disclosure.HEAD
    assert PHRASE in disclosure.HEAD


def test_install_md_keeps_the_space_between_only_and_network() -> None:
    text = (REPO / "docs" / "INSTALL.md").read_text(encoding="utf-8")
    assert "onlynetwork" not in text
    assert PHRASE in text
