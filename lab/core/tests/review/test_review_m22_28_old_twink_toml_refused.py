# Probe from review of m22/28-twink-link-builder; reproduces a player's twink.toml copied from v0.4.0 (with [planner] origin and path) being refused, which breaks the whole Twink panel.
"""Owner ruling (2026-11-30, relayed by the conductor during the M22-28
review): a `twink.toml` that still sets `[planner] origin` or `path`, as
the file shipped in v0.4.0 did, is read with those two keys ignored and one
note that they no longer apply; it is not refused.

Constructed: the `[planner]` section exactly as v0.4.0 shipped it, plus one
changed class word, in a `tmp_path` user config. Positive control: a key
`[planner]` never had is still refused. Nothing reads or writes an install.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from wowlab_core import twink

VERSION = "1.60.1.70888"
OLD_PLANNER = (
    "[planner]\n"
    'origin = "https://forevertwinking.com"\n'
    'path = "/planner"\n'
    "\n"
    "[planner.classes]\n"
    'WARLOCK = "affliction"\n'
)


def _user_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, text: str) -> None:
    mine = tmp_path / "config" / twink.CONFIG_FILE
    mine.parent.mkdir()
    mine.write_text(text, encoding="utf-8")
    monkeypatch.setattr(twink, "user_config_path", lambda: mine)


def test_an_old_planner_section_is_read_not_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _user_file(tmp_path, monkeypatch, OLD_PLANNER)
    source = twink.load_config()  # the branch raises TwinkConfigError here
    assert source.source == "user"
    # The words of the same file still apply; the address is the builder's.
    assert source.config.planner.classes["WARLOCK"] == "affliction"
    assert twink.planner_link(source.config, "WARLOCK", 5, 29, version=VERSION) == (
        "https://forevertwinking.com/planner?class=affliction&race=undead&bracket=l29",
        None,
    )


def test_an_old_origin_elsewhere_still_cannot_move_the_link(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _user_file(tmp_path, monkeypatch, OLD_PLANNER.replace("forevertwinking.com", "evil.example"))
    config = twink.load_config().config
    link, _ = twink.planner_link(config, "WARLOCK", 5, 29, version=VERSION)
    assert link is not None and link.startswith("https://forevertwinking.com/planner?")


def test_positive_control_an_unknown_planner_key_is_still_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _user_file(tmp_path, monkeypatch, '[planner]\nquery = "x"\n')
    with pytest.raises(twink.TwinkConfigError, match="unknown key query"):
        twink.load_config()
