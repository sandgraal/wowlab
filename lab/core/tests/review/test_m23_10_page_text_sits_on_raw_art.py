# Probe from review of m23/10-faction-tokens; reproduces page titles, intros and tabs sitting on the raw art layer under [data-faction]
"""ADR-0041's plan, "Visual design": text never sits on raw art; panels over
art are at least 0.92 opaque. Under `[data-faction]` the branch makes `body`
transparent so the fixed `.art-ground` shows "between the cards", but the
page title, the intro, the tabs and the section headings sit directly in
`main > section`, outside every panel: once M23-11 gives `.art-ground img`
a picture, they are drawn on it. The grader lays only the scrims over white
and black, never the page's own ground, so it passes.

Constructed (the extremes stand for any picture); reads page.css and
page.html only."""

from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_ui_contrast as t

# Elements the shell puts straight into `main` or `main > section`, with no
# painted container between them and the page's ground.
_ON_PAGE = (".page-title", ".intro", ".tab")
# Rules that could give that ground a scrim of its own.
_PAGE_GROUNDS = ("main", "main > section", "section", "body", "html")


def _ground_alpha(rules: list[t.Rule], scheme: dict[str, str]) -> float:
    """The most opaque ground a faction rule gives the page under its text."""
    best = 0.0
    for rule in rules:
        for selector in rule.selectors:
            plain = re.sub(r"^\[data-faction[^\]]*\]\s*", "", selector)
            if selector.startswith("[data-faction") and plain in _PAGE_GROUNDS:
                for _rgb, alpha in t._background(rule, scheme):
                    best = max(best, alpha)
    return best


def _colour(rules: list[t.Rule], selector: str) -> str:
    """The text colour the selector's own top-level rule sets."""
    found = [
        r.decls["color"]
        for r in rules
        if not r.media and selector in r.selectors and "color" in r.decls
    ]
    assert found, selector
    return found[0]


def test_the_shell_puts_page_text_outside_every_panel() -> None:
    html = (t._TEMPLATES / "page.html").read_text(encoding="utf-8")
    assert '<h2 class="page-title">' in html
    assert '<p class="intro">' in html
    assert re.search(r'<div class="art-ground"[^>]*><img', html)


def test_positive_control_a_panel_scrim_over_a_white_picture_passes() -> None:
    rules = t._rules()
    for name, scheme in t._faction_schemes(rules).items():
        (scrim,) = t._colours("var(--faction-scrim)", scheme)
        ground = t._over(scrim, (255.0, 255.0, 255.0))
        ((muted, _),) = t._colours("var(--muted)", scheme)
        assert t._ratio(muted, ground) >= 4.5, name


def test_page_text_does_not_sit_on_a_raw_picture() -> None:
    rules = t._rules()
    failures = []
    for name, scheme in t._faction_schemes(rules).items():
        alpha = _ground_alpha(rules, scheme)
        if alpha >= 0.92:
            continue
        for selector in _ON_PAGE:
            colour = _colour(rules, selector)
            ((fore, _),) = t._colours(colour, scheme)
            ratio = t._ratio(fore, (255.0, 255.0, 255.0))
            if ratio < 4.5:
                failures.append(
                    f"{name}: {selector} on a white picture {ratio:.2f}:1 (page ground alpha {alpha})"
                )
    assert failures == []
