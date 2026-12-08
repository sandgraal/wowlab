"""Colour contrast and layout rules of `wowlab ui`'s style sheet (M16-30;
EV-28, from a11y:F5, F6, F8, F9, F10 and designer:F11 of the October 2026
outside evaluation).

The page's style is `page.css` plus the item-quality rules the server makes
from the shipped `gear_slots.toml` (`ui._colour_rules`). This file parses
that text, with no browser, and grades:

- every text colour against every surface it can sit on, at 4.5:1, or 3:1
  for large text (WCAG 1.4.3: at least 24 px, or 18.66 px bold), and every
  focus ring against the surfaces around it at 3:1 (WCAG 1.4.11), in every
  colour scheme the sheet declares;
- the reflow rules (the tab strip wraps, the Commands panes stack on a
  narrow window), a forced-colours rule for every selection state, and the
  heading order of each tab panel.

The palette is read, never listed. A scheme is the `:root` block (named by
its own `color-scheme`) and each `@media (prefers-color-scheme: …)` block
that overrides it; every custom property is resolved per scheme. Surfaces
are read from the rules too: a region (the parchment detail pane, the gear
table, which stays dark in both schemes, and the rest of the page, called
the chrome here) has the backgrounds of its root rules and of every rule in
it that paints a background and leaves the text colour to another rule. A
rule that sets a text colour is graded on its own background when it paints
one. Otherwise it is graded on every surface of its region, and also on the
ground of each container that holds it (a rule that paints a background and
sets its own text colour: its descendant selectors, and the few children
`_CHILDREN` names by class) and, for a state such as `:disabled`, on the
ground its plain rule paints. A hover or pressed state that only paints a
ground is graded with its plain rule's text colour. A new token or a new
scheme is graded without a change here; a container whose children are not
its descendant selectors needs a row in `_CHILDREN`.

A browser check of the reflow at 320 CSS px is at the end; it runs only when
Node can load Playwright and launch Chromium (CI's "Lint, typecheck, tests"
job installs both since M23-14, pinned in `.github/playwright/`).
"""

from __future__ import annotations

import itertools
import json
import re
import shutil
import subprocess
import threading
from collections.abc import Iterator
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

import pytest
import test_ui_bnet as ui_bnet
import test_ui_explorer as first_stage
from _browser import no_browser
from typer.testing import CliRunner

from wowlab_core import bnet, cli, ui

home = first_stage.home
install = first_stage.install
server = first_stage.server

_TEMPLATES = Path(ui.__file__).resolve().parent / "templates"

# ─── reading the sheet ───────────────────────────────────────────────────────


@dataclass(frozen=True)
class Rule:
    media: str  # the enclosing @media condition, "" at the top level
    selectors: tuple[str, ...]
    decls: dict[str, str]


def _strip_comments(css: str) -> str:
    return re.sub(r"/\*.*?\*/", "", css, flags=re.DOTALL)


def _block_end(css: str, start: int) -> int:
    """The index of the `}` that closes the `{` at `start`."""
    depth = 0
    for i in range(start, len(css)):
        if css[i] == "{":
            depth += 1
        elif css[i] == "}":
            depth -= 1
            if depth == 0:
                return i
    raise AssertionError("unbalanced braces in the style sheet")


def _parse(css: str, media: str = "") -> list[Rule]:
    rules: list[Rule] = []
    pos = 0
    text = _strip_comments(css)
    while True:
        brace = text.find("{", pos)
        if brace < 0:
            assert not text[pos:].strip(), text[pos:]
            return rules
        prelude = text[pos:brace].strip()
        end = _block_end(text, brace)
        inner = text[brace + 1 : end]
        if prelude.startswith("@media"):
            condition = prelude[len("@media") :].strip()
            rules += _parse(inner, f"{media} and {condition}" if media else condition)
        else:
            assert not prelude.startswith("@"), prelude
            decls: dict[str, str] = {}
            for part in inner.split(";"):
                if ":" in part:
                    name, value = part.split(":", 1)
                    decls[name.strip().lower()] = value.strip()
            selectors = tuple(s.strip() for s in prelude.split(",") if s.strip())
            rules.append(Rule(media, selectors, decls))
        pos = end + 1


def _sheet() -> str:
    return (_TEMPLATES / "page.css").read_text(encoding="utf-8") + ui._colour_rules()


def _rules() -> list[Rule]:
    return _parse(_sheet())


# ─── schemes and colours ─────────────────────────────────────────────────────

Rgb = tuple[float, float, float]


def _schemes(rules: list[Rule]) -> dict[str, dict[str, str]]:
    """Each colour scheme's custom properties: the top-level `:root`, named
    by its `color-scheme`, and each `prefers-color-scheme` block over it."""
    base: dict[str, str] = {}
    for rule in rules:
        if not rule.media and ":root" in rule.selectors:
            base.update(rule.decls)
    default = base.get("color-scheme", "").split()
    assert default, "the :root block names no color-scheme"
    schemes = {default[0]: base}
    for rule in rules:
        found = re.search(r"prefers-color-scheme:\s*([a-z]+)", rule.media)
        if found and ":root" in rule.selectors:
            schemes[found.group(1)] = {**base, **rule.decls}
    return schemes


def _hex(text: str) -> Rgb:
    return _hex_alpha(text)[0]


def _hex_alpha(text: str) -> tuple[Rgb, float]:
    """`#rgb`, `#rgba`, `#rrggbb` or `#rrggbbaa`."""
    digits = text.lstrip("#")
    if len(digits) in (3, 4):
        digits = "".join(c * 2 for c in digits)
    assert len(digits) in (6, 8), f"not a hex colour: {text}"
    rgb = (int(digits[0:2], 16), int(digits[2:4], 16), int(digits[4:6], 16))
    return rgb, (int(digits[6:8], 16) / 255 if len(digits) == 8 else 1.0)


_COLOUR = re.compile(
    r"var\((--[\w-]+)\)|#[0-9a-fA-F]+\b|rgba?\([^)]*\)|(-?[A-Za-z][\w-]*)(\()?|-?[\d.]+[a-z%]*|[\s,/()]+"
)
# What a colour-bearing value may hold besides colours: gradient functions
# and their words, border and outline words, and the keywords that paint
# nothing. Anything else (a named colour, `hsl()`, `oklch()`, `color-mix()`,
# a system colour outside forced colours) fails the read, so a colour the
# grade cannot read is never left ungraded.
_GRADIENTS = {
    "linear-gradient",
    "radial-gradient",
    "repeating-linear-gradient",
    "repeating-radial-gradient",
}
_WORDS = {
    "none", "transparent", "inherit", "initial", "unset", "currentcolor",
    "solid", "dotted", "dashed", "double", "groove", "ridge", "inset", "outset", "auto",
    "to", "at", "top", "bottom", "left", "right", "center", "ellipse", "circle",
    "closest-side", "closest-corner", "farthest-side", "farthest-corner",
    "fixed", "scroll", "local", "no-repeat", "repeat", "repeat-x", "repeat-y", "cover", "contain",
    "border-box", "padding-box", "content-box", "thin", "medium", "thick",
}  # fmt: skip


def _colours(value: str, scheme: dict[str, str]) -> list[tuple[Rgb, float]]:
    """Every colour in a declaration's value, gradient stops included, as
    (rgb, alpha), `var()` resolved in the scheme. The keywords that paint
    nothing give nothing; any colour syntax this reader does not know
    raises, so it cannot pass unread."""
    out: list[tuple[Rgb, float]] = []
    pos = 0
    while pos < len(value):
        found = _COLOUR.match(value, pos)
        assert found, f"cannot read {value[pos:]!r} in {value!r}"
        pos = found.end()
        token = found.group(0)
        if found.group(1):
            name = found.group(1)
            assert name in scheme, f"{name} is used but not declared"
            out += _colours(scheme[name], scheme)
        elif token.startswith("#"):
            out.append(_hex_alpha(token))
        elif token.startswith("rgb"):
            parts = [p.strip() for p in token[token.index("(") + 1 : -1].split(",")]
            assert len(parts) in (3, 4), f"cannot read {token!r}"
            rgb = (float(parts[0]), float(parts[1]), float(parts[2]))
            out.append((rgb, float(parts[3]) if len(parts) == 4 else 1.0))
        elif found.group(2):
            word = found.group(2).lower()
            known = word in _GRADIENTS if found.group(3) else word in _WORDS
            assert known, f"cannot read the colour {token!r} in {value!r}"
    return out


def test_constructed_colour_syntax_the_reader_does_not_know_raises() -> None:
    assert _colours("#0a73611f", {}) == [((10, 115, 97), 0x1F / 255)]
    assert _colours("#fff8", {}) == [((255, 255, 255), 0x88 / 255)]
    assert _colours("2px solid none", {}) == []
    for value in (
        "white",
        "hsl(40 50% 50%)",
        "oklch(0.7 0.1 80)",
        "color-mix(in srgb, #fff, #000)",
        "Highlight",
    ):
        with pytest.raises(AssertionError):
            _colours(value, {})


def _over(top: tuple[Rgb, float], under: Rgb) -> Rgb:
    rgb, alpha = top
    return (
        rgb[0] * alpha + under[0] * (1 - alpha),
        rgb[1] * alpha + under[1] * (1 - alpha),
        rgb[2] * alpha + under[2] * (1 - alpha),
    )


def _luminance(rgb: Rgb) -> float:
    def channel(c: float) -> float:
        s = c / 255
        return s / 12.92 if s <= 0.04045 else ((s + 0.055) / 1.055) ** 2.4

    r, g, b = (channel(c) for c in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _ratio(a: Rgb, b: Rgb) -> float:
    hi, lo = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def test_the_contrast_formula_matches_wcag() -> None:
    assert round(_ratio((0, 0, 0), (255, 255, 255)), 2) == 21.0
    assert round(_ratio((255, 255, 255), (255, 255, 255)), 2) == 1.0
    # The evaluation's own figure (a11y:F5): dark gold on the parchment.
    assert round(_ratio(_hex("#e3bb55"), _hex("#e4d0a2")), 2) == 1.2


# ─── regions and surfaces ────────────────────────────────────────────────────

# Each region: the selector words that put a rule in it, and the rules whose
# background is the region's own. The first region whose word a selector
# holds wins; the chrome holds the rest.
_REGIONS: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    # The detail pane: its own rules, and the hint and preview boxes the
    # script draws inside it.
    "parchment": ((".parchment", "#explain", ".hint", ".preview"), (".parchment",)),
    # The gear: since M18-05 each slot is a row on its own dark ground.
    "gear": ((".gear-",), (".gear-row",)),
    "chrome": ((), ("html", "body", ".banner", ".panel")),
}
# Painted surfaces that hold none of the page's text: the Looks frame shows a
# page with its own style sheet, graded with that page.
_NOT_TEXT_SURFACES = (".looks-frame",)
_BACKGROUND = ("background", "background-color")
# A picture can be any colour: what sits over one is graded over both ends.
_ART_EXTREMES: list[Rgb] = [(255.0, 255.0, 255.0), (0.0, 0.0, 0.0)]


def _region(selector: str) -> str:
    for name, (words, _roots) in _REGIONS.items():
        if any(word in selector for word in words):
            return name
    return "chrome"


def _forced(rule: Rule) -> bool:
    return "forced-colors" in rule.media


def _background(rule: Rule, scheme: dict[str, str]) -> list[tuple[Rgb, float]]:
    out: list[tuple[Rgb, float]] = []
    for name in _BACKGROUND:
        if name in rule.decls:
            out += _colours(rule.decls[name], scheme)
    return out


def _flatten(paints: list[tuple[Rgb, float]], unders: list[Rgb]) -> list[Rgb]:
    """Opaque surfaces from paints; a translucent paint is laid over each
    surface under it."""
    out: list[Rgb] = []
    for paint in paints:
        if paint[1] >= 1.0:
            out.append(paint[0])
        else:
            out += [_over(paint, under) for under in unders]
    return out


_STATE = re.compile(r"(?::[\w-]+(?:\([^)]*\))?|\[[^\]]*\])+$")


def _state_text(rules: list[Rule], selector: str) -> str | None:
    """For a state of one element (`.x:hover`, `.x[aria-pressed="true"]`),
    the text colour its plain rule (`.x`) sets, if one does."""
    plain = _STATE.sub("", selector)
    if plain == selector or not plain:
        return None
    colour = None
    for rule in rules:
        if not rule.media and plain in rule.selectors and "color" in rule.decls:
            colour = rule.decls["color"]
    return colour


def _painters(rules: list[Rule]) -> Iterator[tuple[Rule, str]]:
    """Every top-level selector that paints a background and sets no text
    colour, outside the frame that holds no text of the page's."""
    for rule in rules:
        if rule.media or "color" in rule.decls or not any(n in rule.decls for n in _BACKGROUND):
            continue
        for selector in rule.selectors:
            if not any(word in selector for word in _NOT_TEXT_SURFACES):
                yield rule, selector


def _surfaces(rules: list[Rule], scheme: dict[str, str]) -> dict[str, list[Rgb]]:
    """Every region's surfaces in one scheme: the backgrounds of its root
    rules, then of every rule in it that paints a background and sets no text
    colour, translucent ones over the root's. A painted state of an element
    whose plain rule sets the text colour (a hover, a pressed button) is not
    a shared surface: `_text_pairs` grades that colour on it."""
    out: dict[str, list[Rgb]] = {}
    for name, (_words, roots) in _REGIONS.items():
        base: list[Rgb] = []
        for rule in rules:
            if rule.media and "prefers-color-scheme" not in rule.media:
                continue
            if any(s in roots for s in rule.selectors):
                base += [c for c, a in _background(rule, scheme) if a >= 1.0]
        assert base, f"the {name} region has no background"
        found = list(base)
        for rule, selector in _painters(rules):
            if selector in roots or _region(selector) != name:
                continue
            if _state_text(rules, selector) is not None:
                continue
            # A panel over the art layer (M23-10) may sit on any picture: its
            # scrim is laid over the two extremes too.
            unders = base + _ART_EXTREMES if selector.startswith("[data-faction") else base
            found += _flatten(_background(rule, scheme), unders)
        out[name] = sorted(set(found))
    return out


# ─── text size ───────────────────────────────────────────────────────────────

_HEADING_EM = {"h1": 2.0, "h2": 1.5, "h3": 1.17, "h4": 1.0}


def _font(rules: list[Rule], rule: Rule, selector: str) -> dict[str, str]:
    """The font size and weight of a selector: those of the top-level rules
    for the same element with fewer qualifiers (`.gear-name` for
    `.gear-name.colour-x`), then its own rule's."""
    out: dict[str, str] = {}
    for other in rules:
        if other.media:
            continue
        for plain in other.selectors:
            if plain != selector and selector.startswith(plain) and selector[len(plain)] in ".:[":
                out.update({k: v for k, v in other.decls.items() if k.startswith("font-")})
    out.update({k: v for k, v in rule.decls.items() if k.startswith("font-")})
    return out


def _large(font: dict[str, str], selector: str) -> bool:
    """Large text in WCAG's sense: 24 px, or 18.66 px bold. A heading
    selector with no size of its own has the browser's default size and
    weight."""
    tail = re.split(r"[\s>+~]+", selector.strip())[-1]
    element = re.match(r"[a-z0-9]+", tail)
    heading = element.group(0) if element and element.group(0) in _HEADING_EM else None
    size = font.get("font-size")
    if size and size.endswith("rem"):
        px = float(size[:-3]) * 16
    elif size and re.fullmatch(r"[0-9.]+px", size):
        # Wellspring (M16-52) sets its type scale in px: `item-name` is 19px.
        px = float(size[:-2])
    elif heading:
        px = _HEADING_EM[heading] * 16
    else:
        px = 16.0
    weight = font.get("font-weight", "bold" if heading else "normal")
    bold = weight == "bold" or (weight.isdigit() and int(weight) >= 700)
    return px >= 24 or (bold and px >= 18.66)


# ─── the grades ──────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Pair:
    scheme: str
    selector: str
    what: str
    fore: Rgb
    back: Rgb
    need: float

    @property
    def ratio(self) -> float:
        return _ratio(self.fore, self.back)


# A container paints its own ground and sets its own text colour, and holds
# other rules' text: its descendant selectors, and these children, which the
# script puts inside it under a class of their own.
_CHILDREN = {
    ".jt": re.compile(r"\.jt-(?!raw\b)"),
    ".macro-body": re.compile(r"\.macro-line\b"),
    "pre": re.compile(r"#(stdout|stderr)$"),
}


def _containers(rules: list[Rule]) -> Iterator[tuple[Rule, str]]:
    for rule in rules:
        if rule.media or "color" not in rule.decls or not any(n in rule.decls for n in _BACKGROUND):
            continue
        for selector in rule.selectors:
            if not any(word in selector for word in _NOT_TEXT_SURFACES):
                yield rule, selector


def _grounds(
    rules: list[Rule], selector: str, scheme: dict[str, str], surfaces: dict[str, list[Rgb]]
) -> list[Rgb]:
    """The grounds a colour rule's text sits on besides its region's
    surfaces: the ground of every container that holds it, and, for a state
    (`#run:disabled`), the ground its plain rule (`#run`) paints."""
    out: list[Rgb] = []
    for rule, outer in _containers(rules):
        children = _CHILDREN.get(outer)
        inside = re.match(re.escape(outer) + r"\s*[\s>]\s*\S", selector) is not None
        if inside or (children is not None and children.match(selector)):
            out += _flatten(_background(rule, scheme), surfaces[_region(outer)])
    plain = _STATE.sub("", selector)
    if plain and plain != selector:
        for rule in rules:
            if not rule.media and plain in rule.selectors:
                out += _flatten(_background(rule, scheme), surfaces[_region(plain)])
    return out


def _text_pairs(
    rules: list[Rule] | None = None, schemes: dict[str, dict[str, str]] | None = None
) -> list[Pair]:
    rules = _rules() if rules is None else rules
    schemes = _schemes(rules) if schemes is None else schemes
    pairs: list[Pair] = []
    for scheme_name, scheme in schemes.items():
        surfaces = _surfaces(rules, scheme)
        for rule in rules:
            if _forced(rule) or "color" not in rule.decls:
                continue
            found = re.search(r"prefers-color-scheme:\s*([a-z]+)", rule.media)
            if rule.media and not found:
                continue
            if found and found.group(1) != scheme_name:
                continue
            fores = _colours(rule.decls["color"], scheme)
            for selector in rule.selectors:
                if selector.startswith("::") and selector != "::placeholder":
                    continue
                region = surfaces[_region(selector)]
                own = _background(rule, scheme)
                if own:
                    backs = _flatten(own, region)
                else:
                    backs = sorted(set(region + _grounds(rules, selector, scheme, surfaces)))
                need = 3.0 if _large(_font(rules, rule, selector), selector) else 4.5
                for fore, _alpha in fores:
                    for back in backs:
                        pairs.append(Pair(scheme_name, selector, "text", fore, back, need))
        for rule, selector in _painters(rules):
            text = _state_text(rules, selector)
            if text is None:
                continue
            backs = _flatten(_background(rule, scheme), surfaces[_region(selector)])
            for fore, _alpha in _colours(text, scheme):
                for back in backs:
                    pairs.append(Pair(scheme_name, selector, "text", fore, back, 4.5))
    return pairs


_FOCUS = re.compile(r":focus(-visible)?\b")


def _ring_colour(rule: Rule, scheme: dict[str, str]) -> list[tuple[Rgb, float]]:
    if "outline-color" in rule.decls:
        return _colours(rule.decls["outline-color"], scheme)
    if "outline" in rule.decls:
        return _colours(rule.decls["outline"], scheme)
    return []


def _focus_pairs() -> list[Pair]:
    """The focus ring each region draws: the ring of a focus rule scoped to
    the region when there is one, else the page-wide one; graded against
    every surface of the region, since the ring sits outside the control."""
    rules = _rules()
    pairs: list[Pair] = []
    for scheme_name, scheme in _schemes(rules).items():
        surfaces = _surfaces(rules, scheme)
        focus = [
            (selector, rule)
            for rule in rules
            if not rule.media and _ring_colour(rule, scheme)
            for selector in rule.selectors
            if _FOCUS.search(selector)
        ]
        page_wide = [(s, r) for s, r in focus if _FOCUS.sub("", s).strip() == ""]
        assert page_wide, "no page-wide focus ring"
        for region, backs in surfaces.items():
            words = _REGIONS[region][0]
            scoped = [(s, r) for s, r in focus if any(w in s for w in words) and " " in s.strip()]
            for selector, rule in scoped or page_wide:
                for fore, _alpha in _ring_colour(rule, scheme):
                    for back in backs:
                        pairs.append(
                            Pair(scheme_name, selector, f"focus ring ({region})", fore, back, 3.0)
                        )
    return pairs


def _failures(pairs: list[Pair]) -> list[str]:
    def css(rgb: Rgb) -> str:
        return "#" + "".join(f"{round(c):02x}" for c in rgb)

    return sorted(
        {
            f"{p.scheme}: {p.selector} {p.what} {css(p.fore)} on {css(p.back)} "
            f"is {p.ratio:.2f}:1, needs {p.need}:1"
            for p in pairs
            if p.ratio < p.need
        }
    )


def test_the_sheet_declares_one_dark_scheme_and_every_region_has_surfaces() -> None:
    # M18-03: the companion design has one dark theme (Wellspring had two).
    rules = _rules()
    schemes = _schemes(rules)
    assert set(schemes) == {"dark"}
    for scheme in schemes.values():
        surfaces = _surfaces(rules, scheme)
        assert all(surfaces.values()), surfaces


def test_every_text_colour_meets_aa_on_every_surface_in_every_scheme() -> None:
    pairs = _text_pairs()
    assert {p.scheme for p in pairs} == {"dark"}
    assert len(pairs) > 100
    assert _failures(pairs) == []


def test_every_focus_ring_meets_three_to_one_in_every_scheme() -> None:
    pairs = _focus_pairs()
    assert {p.scheme for p in pairs} == {"dark"}
    assert {p.what for p in pairs} >= {
        "focus ring (parchment)",
        "focus ring (chrome)",
        "focus ring (gear)",
    }
    assert _failures(pairs) == []


def test_the_focus_ring_is_one_ring_everywhere() -> None:
    """M16-52 kept one focus ring for every focusable element, 2px solid,
    offset 2px, the detail pane and the gear table included; the focus-ring
    test above grades this one ring on every region's surfaces. M18-03 draws
    it in the companion's `link` colour (it was Wellspring's `wellspring`)."""
    rules = _rules()
    focus = [
        (selector, rule)
        for rule in rules
        if not rule.media
        for selector in rule.selectors
        if _FOCUS.search(selector) and ("outline" in rule.decls or "outline-color" in rule.decls)
    ]
    assert [s for s, _ in focus] == [":focus-visible"], focus
    ring = focus[0][1].decls
    assert ring["outline"] == "2px solid var(--link)"
    assert ring["outline-offset"] == "2px"


def test_the_grader_sees_a_failing_pair_constructed() -> None:
    """The grade fails when it should: a ring drawn in the hairline token
    (`line`, decorative, never a state) on the detail pane is caught on every
    one of its surfaces, in every scheme."""
    rules = _rules()
    for name, scheme in _schemes(rules).items():
        hairline = _colours("var(--line)", scheme)[0][0]
        codex = _surfaces(rules, scheme)["parchment"]
        bad = [Pair(name, ":focus-visible", "ring", hairline, back, 3.0) for back in codex]
        assert len(_failures(bad)) == len(set(codex)), name


# ─── the token pairs of the companion design (M18-03) ───────────────────────

# COMPANION.md names the grounds each token is drawn on: text and `muted` on
# every ground, `faint` at 12 px and up on `bar` and the cards, the accent
# fill under its own dark text, the force colours on their own grounds, and
# the focus ring (`link`) at 3:1 on every surface it can land on. The control
# border is graded at 3:1 on the grounds a field sits on. Wellspring's pairs
# (M16-52) went with its tokens.
_GROUNDS = ("bg", "bar", "surface", "hover", "selected")
_FORCES = ("order", "ruin", "void", "stone", "astral", "blight")
_TOKEN_PAIRS: list[tuple[str, tuple[str, ...], float]] = [
    ("text", _GROUNDS, 4.5),
    ("muted", _GROUNDS, 4.5),
    ("faint", ("bg", "bar", "surface", "hover"), 4.5),
    ("accent", ("bg", "bar", "surface"), 4.5),
    ("ok", ("bg", "bar", "surface"), 4.5),
    ("link", _GROUNDS, 4.5),
    ("prof", ("bg", "bar", "surface"), 4.5),
    ("on-accent", ("accent",), 4.5),
    ("ruin", (*_GROUNDS, "ruin-bg"), 4.5),
    *[(force, (f"{force}-bg",), 4.5) for force in _FORCES],
    *[(f"{force}-border", (f"{force}-bg",), 3.0) for force in _FORCES],
    *[(f"jt-{kind}", ("bar",), 4.5) for kind in ("key", "string", "number", "literal")],
    ("gear-text", ("gear-ground", "gear-detail"), 4.5),
    ("gear-muted", ("gear-ground", "gear-detail"), 4.5),
    ("gear-heading", ("gear-ground", "gear-detail"), 4.5),
    ("control", ("bar", "surface"), 3.0),
    # the focus ring, on every surface it can land on
    ("link", (*_GROUNDS, "gear-ground", "gear-detail"), 3.0),
]


def test_every_token_pair_the_design_names_meets_its_ratio() -> None:
    rules = _rules()
    schemes = _schemes(rules)
    assert set(schemes) == {"dark"}
    pairs: list[Pair] = []
    for name, scheme in schemes.items():
        for fore, backs, need in _TOKEN_PAIRS:
            (front, alpha), *rest = _colours(f"var(--{fore})", scheme)
            assert alpha == 1.0 and not rest, fore
            for back in backs:
                (ground, under), *more = _colours(f"var(--{back})", scheme)
                assert under == 1.0 and not more, back
                pairs.append(Pair(name, f"--{fore} on --{back}", "token", front, ground, need))
    assert len(pairs) == sum(len(backs) for _fore, backs, _need in _TOKEN_PAIRS)
    assert _failures(pairs) == []


def test_constructed_the_token_grader_fails_a_bad_pair() -> None:
    """The pair grade above fails when it should: `line-strong`, which is a
    border and never text, does not read as text on a card."""
    scheme = _schemes(_rules())["dark"]
    strong = _colours("var(--line-strong)", scheme)[0][0]
    card = _colours("var(--surface)", scheme)[0][0]
    assert _failures([Pair("dark", "--line-strong on --surface", "token", strong, card, 4.5)])


# ─── the faction themes and the art layer (M23-10) ──────────────────────────

# `<html data-faction="…">` (ADR-0041) sets the faction tokens; each block is
# a scheme of its own: the dark `:root` with the block's properties over it.
_FACTION = re.compile(r'^(?::root|html)?\[data-faction="([a-z]+)"\]$')
_FACTIONS = {"alliance", "horde", "neutral"}
# A rule paints art when it styles the art layer or an art box, or anything
# inside one: text never sits on a picture (COMPANION.md, Art).
_ART = re.compile(r"\.art-[\w-]+")
_TEXT_COLOUR = ("color", "-webkit-text-fill-color")


def _faction_schemes(rules: list[Rule]) -> dict[str, dict[str, str]]:
    (base,) = _schemes(rules).values()
    out: dict[str, dict[str, str]] = {}
    for rule in rules:
        for selector in rule.selectors:
            found = _FACTION.match(selector)
            if found:
                assert not rule.media, f"a faction block under @media {rule.media}"
                out[found.group(1)] = {**out.get(found.group(1), base), **rule.decls}
    return out


def _art_text(rules: list[Rule]) -> list[str]:
    """Every rule that paints art and also sets a text colour."""
    return [
        f"{rule.media} {selector} {{ {name}: {rule.decls[name]} }}"
        for rule in rules
        for selector in rule.selectors
        if _ART.search(selector)
        for name in _TEXT_COLOUR
        if name in rule.decls
    ]


def test_each_faction_block_is_graded_as_a_scheme_at_aa() -> None:
    """Every text colour on every surface, as in the dark scheme, in each
    faction's scheme: the no-art gradient and its motif are chrome surfaces,
    and the scrim of a panel over art is laid over white and over black."""
    rules = _rules()
    schemes = _faction_schemes(rules)
    assert set(schemes) == _FACTIONS
    for name, scheme in schemes.items():
        for token in ("faction-accent", "faction-ground", "faction-scrim", "faction-motif"):
            assert scheme[f"--{token}"] != _schemes(rules)["dark"][f"--{token}"], (name, token)
    pairs = _text_pairs(rules, schemes)
    assert {p.scheme for p in pairs} == _FACTIONS
    assert len(pairs) > 300
    assert _failures(pairs) == []


def test_each_faction_token_meets_aa_on_its_grounds() -> None:
    """The faction accent is readable as text on its own ground and on a
    scrim over any picture, so the page may draw words in it; the body text
    tokens likewise."""
    pairs: list[Pair] = []
    for name, scheme in _faction_schemes(_rules()).items():
        (ground, alpha), *rest = _colours("var(--faction-ground)", scheme)
        assert alpha == 1.0 and not rest, name
        (scrim,) = _colours("var(--faction-scrim)", scheme)
        backs = [ground, *_flatten([scrim], [ground, *_ART_EXTREMES])]
        for fore in ("faction-accent", "text", "muted", "faint", "link"):
            ((front, opaque),) = _colours(f"var(--{fore})", scheme)
            assert opaque == 1.0, (name, fore)
            for back in backs:
                pairs.append(Pair(name, f"--{fore}", "faction token", front, back, 4.5))
    assert len(pairs) == 3 * 5 * 4
    assert _failures(pairs) == []


def test_panels_over_art_are_at_least_92_percent_opaque() -> None:
    """Every ground a faction rule paints, and every scrim, is at least 0.92
    opaque in every faction, and the cards and panels are among them."""
    rules = _rules()
    over = [r for r in rules if any(s.startswith("[data-faction") for s in r.selectors)]
    painted = {s for r in over if any(n in r.decls for n in _BACKGROUND) for s in r.selectors}
    assert {
        "[data-faction] .banner",
        "[data-faction] .tabs",
        "[data-faction] main > section",
        "[data-faction] .panel",
        "[data-faction] .parchment",
        "[data-faction] .char-card",
    } <= painted
    for name, scheme in _faction_schemes(rules).items():
        (scrim,) = _colours("var(--faction-scrim)", scheme)
        assert scrim[1] >= 0.92, name
        for rule in over:
            for _rgb, alpha in _background(rule, scheme):
                assert alpha >= 0.92, (name, rule.selectors, alpha)


_VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}  # fmt: skip
_SIMPLE = re.compile(r"[a-z][a-z0-9]*|\.[\w-]+")


@dataclass
class _Element:
    tag: str
    classes: tuple[str, ...]
    parent: _Element | None
    text: str = ""
    children: list[_Element] | None = None


class _Shell(HTMLParser):
    """The page shell as a tree of elements, with each one's own text."""

    def __init__(self, html: str) -> None:
        super().__init__()
        self.root = _Element("#document", (), None, children=[])
        self._open = self.root
        self.feed(html)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        classes = tuple((dict(attrs).get("class") or "").split())
        element = _Element(tag, classes, self._open, children=[])
        assert self._open.children is not None
        self._open.children.append(element)
        if tag not in _VOID:
            self._open = element

    def handle_endtag(self, tag: str) -> None:
        if tag in _VOID:
            return
        while self._open.tag != tag:
            assert self._open.parent is not None, tag
            self._open = self._open.parent
        assert self._open.parent is not None
        self._open = self._open.parent

    def handle_data(self, data: str) -> None:
        self._open.text += data


def _simple(part: str, element: _Element | None) -> bool:
    """`tag`, `.class` or `tag.class`, nothing else (a new form fails)."""
    words = _SIMPLE.findall(part)
    assert "".join(words) == part, f"the shell grade cannot read {part!r}"
    return element is not None and all(
        word[1:] in element.classes if word.startswith(".") else word == element.tag
        for word in words
    )


def _matches(selector: str, element: _Element) -> bool:
    """A scrim selector after `[data-faction]`: `x` or `x > y`."""
    parts = [p.strip() for p in selector.split(">")]
    assert len(parts) in (1, 2) and all(parts), f"the shell grade cannot read {selector!r}"
    if len(parts) == 2:
        return _simple(parts[1], element) and _simple(parts[0], element.parent)
    return _simple(parts[0], element)


def _on_raw_art(rules: list[Rule], html: str) -> list[str]:
    """Under `[data-faction]` the page's ground is the art layer unless a
    faction rule gives `html` or `body` a ground at least 0.92 opaque. Then
    each element of the shell from `body` down holds no text of its own until
    a faction rule gives it a scrim (every ground it paints at least 0.92
    opaque, in every faction): the elements whose own text would be drawn
    on a picture. The art layer itself and the visually hidden are skipped."""
    schemes = _faction_schemes(rules)
    scrims: list[str] = []
    for rule in rules:
        for selector in rule.selectors:
            plain = re.sub(r"^\[data-faction\]\s+", "", selector)
            if rule.media or plain == selector or not any(n in rule.decls for n in _BACKGROUND):
                continue
            paints = [_background(rule, scheme) for scheme in schemes.values()]
            if all(p and all(alpha >= 0.92 for _rgb, alpha in p) for p in paints):
                scrims.append(plain)
    if any(page in scrims for page in ("html", "body")):
        return []
    shell = _Shell(html)
    (top,) = [e for e in shell.root.children or [] if e.tag == "html"]
    (body,) = [e for e in top.children or [] if e.tag == "body"]
    found: list[str] = []

    def walk(element: _Element, path: str) -> None:
        for child in element.children or []:
            where = f"{path} > {child.tag}{''.join('.' + c for c in child.classes)}"
            if child.tag == "script" or {"art-ground", "unseen"} & set(child.classes):
                continue
            if any(_matches(s, child) for s in scrims):
                continue
            if child.text.strip():
                found.append(f"{where}: {child.text.strip()[:40]!r}")
            walk(child, where)

    walk(body, "body")
    return found


def test_no_text_of_the_shell_sits_on_raw_art() -> None:
    """The structural half of "text never sits on a picture": the faction
    scheme's text grade above sees only grounds, so it cannot tell a page
    title on the bare page ground (the art) from one in a panel."""
    html = (_TEMPLATES / "page.html").read_text(encoding="utf-8")
    assert _on_raw_art(_rules(), html) == []


def test_constructed_text_on_the_bare_page_ground_is_caught() -> None:
    """With the view's scrim taken away, the page titles and intros are on
    the picture; a line of text loose in `main` is too."""
    html = (_TEMPLATES / "page.html").read_text(encoding="utf-8")
    rules = _rules()
    bare = [
        Rule(
            r.media, tuple(s for s in r.selectors if s != "[data-faction] main > section"), r.decls
        )
        for r in rules
    ]
    found = _on_raw_art(bare, html)
    assert any("h2.page-title" in f for f in found) and any("p.intro" in f for f in found)
    loose = html.replace("<main>", "<main><p>loose words</p>", 1)
    assert any("loose words" in f for f in _on_raw_art(rules, loose))
    # an opaque page ground under the faction puts nothing on the art
    opaque = [*rules, Rule("", ("[data-faction] body",), {"background": "var(--bg)"})]
    assert _on_raw_art(opaque, loose) == []


def test_no_rule_that_paints_art_sets_a_text_colour() -> None:
    rules = _rules()
    assert sum(1 for r in rules for s in r.selectors if _ART.search(s)) >= 10
    assert _art_text(rules) == []


def test_constructed_a_text_colour_on_art_is_refused() -> None:
    for rule in (
        ".art-hero { color: var(--text); }",
        ".art-hero .name { color: var(--text); }",
        "@media (min-width: 1px) { .x, .art-logo { -webkit-text-fill-color: var(--text); } }",
    ):
        assert _art_text(_parse(_sheet() + rule)), rule


def test_constructed_a_thin_scrim_fails_the_faction_grade() -> None:
    """A scrim at 0.6 lets a white picture through: a faction's muted text
    on it fails, which the dark ground alone would hide."""
    rules = _rules()
    thin = [
        Rule(r.media, r.selectors, {**r.decls, "--faction-scrim": "#0c132299"})
        if '[data-faction="alliance"]' in "".join(r.selectors)
        else r
        for r in rules
    ]
    assert any("alliance:" in f for f in _failures(_text_pairs(thin, _faction_schemes(thin))))


# The character banner's band (M25-03) sits over the hero art, inside a
# panel: its ground is graded over both ends of any picture as well as the
# chrome grounds, in the dark scheme and each faction's. The words on it:
# the name, the figures, the class line in each class colour, Choose art,
# and since M25-05 the guild line (its title, link and why there is none).
_BAND_TEXT = (
    ".char-name",
    ".char-stat-word",
    ".char-stat-value",
    ".card-class",
    ".link-button",
    ".profiles-title",
    ".profiles-why",
    ".dressing-link",
)
_CLASS_LINE = re.compile(r"^\.cls-[a-z]+ \.card-class$")


def _band_pairs(rules: list[Rule], *, opaque: bool = True) -> list[Pair]:
    (base,) = _schemes(rules).values()
    schemes = {"dark": base, **_faction_schemes(rules)}
    band = [r for r in rules if not r.media and ".char-band" in r.selectors]
    paints = [r for r in band if any(n in r.decls for n in _BACKGROUND)]
    assert len(paints) == 1, "the band paints its ground in one rule"
    colours = [_declared(s)["color"] for s in _BAND_TEXT]
    colours += [
        r.decls["color"]
        for r in rules
        if not r.media and "color" in r.decls and any(_CLASS_LINE.match(s) for s in r.selectors)
    ]
    assert len(colours) >= len(_BAND_TEXT) + 13, colours
    pairs: list[Pair] = []
    for name, scheme in schemes.items():
        ground = _background(paints[0], scheme)
        assert ground, name
        if opaque:
            assert all(alpha >= 0.92 for _rgb, alpha in ground), (name, ground)
        backs = _flatten(ground, [*_surfaces(rules, scheme)["chrome"], *_ART_EXTREMES])
        for value in colours:
            for fore, _alpha in _colours(value, scheme):
                pairs += [Pair(name, value, "band text", fore, back, 4.5) for back in backs]
        for fore, _alpha in _colours("var(--link)", scheme):
            pairs += [Pair(name, "--link", "band focus ring", fore, back, 3.0) for back in backs]
    return pairs


def test_every_word_on_the_character_band_meets_aa_over_any_art() -> None:
    pairs = _band_pairs(_rules())
    assert {p.scheme for p in pairs} == {"dark", *_FACTIONS}
    assert _failures(pairs) == []


def test_constructed_a_thin_band_fails_its_grade() -> None:
    """A band at 0.6 lets a white picture through: refused for its opacity,
    and, read past that, its words fail over the white end."""
    thin = [
        Rule(r.media, r.selectors, {**r.decls, "background": "#0d101599"})
        if ".char-band" in r.selectors and "background" in r.decls
        else r
        for r in _rules()
    ]
    with pytest.raises(AssertionError, match=r"0\.6"):
        _band_pairs(thin)
    assert any("band text" in f for f in _failures(_band_pairs(thin, opaque=False)))


def test_the_art_layer_crossfades_and_its_boxes_hold_their_shape() -> None:
    """Two stacked pictures crossfade over 400 ms, at once under reduced
    motion; the hero is 1920/620 and the banner's mark (M25-03) and the icon
    boxes have a fixed ratio, so nothing shifts when a picture arrives. The
    motifs are gradients, never a picture (the sheet names no `url(`)."""
    assert _declared(".art-ground")["position"] == "fixed"
    assert _declared(".art-ground img")["transition"] == "opacity 400ms ease"
    assert _declared(".art-ground img", "prefers-reduced-motion: reduce")["transition"] == "none"
    assert _declared(".art-hero")["aspect-ratio"] == "1920 / 620"
    for box in (".art-mark", ".art-icon"):
        assert re.fullmatch(r"\d+( / \d+)?", _declared(box)["aspect-ratio"]), box
    assert "url(" not in (_TEMPLATES / "page.css").read_text(encoding="utf-8")
    html = (_TEMPLATES / "page.html").read_text(encoding="utf-8")
    layer = re.search(r'<div class="art-ground" aria-hidden="true">(.*?)</div>', html)
    assert layer, "no art layer in the shell"
    assert layer.group(1) == '<img alt="" decoding="async" fetchpriority="low">' * 2


# ─── reflow, forced colours, headings ────────────────────────────────────────


def _declared(selector: str, media_word: str = "") -> dict[str, str]:
    out: dict[str, str] = {}
    for rule in _rules():
        if selector in rule.selectors and (
            media_word in rule.media if media_word else not rule.media
        ):
            out.update(rule.decls)
    return out


def test_the_tabs_wrap() -> None:
    assert _declared(".tabs").get("flex-wrap") == "wrap"


def test_the_commands_panes_stack_below_40rem() -> None:
    narrow = [r for r in _rules() if re.search(r"max-width:\s*40rem", r.media)]
    stacked = {s: r.decls for r in narrow for s in r.selectors}
    assert stacked.get(".commands-body", {}).get("flex-direction") == "column"
    assert stacked.get("#commands", {}).get("min-width") == "0"


def test_forced_colours_mark_every_selection() -> None:
    """a11y:F9: under forced colours a background or an inset shadow is
    dropped, so each selected state (the tree row, the picked command, the
    open tab) draws a system-colour outline instead."""
    forced = [r for r in _rules() if "forced-colors: active" in r.media]
    marked = {s for r in forced if "Highlight" in r.decls.get("outline", "") for s in r.selectors}
    page_js = (_TEMPLATES / "page.js").read_text(encoding="utf-8")
    for selector in (
        ".row.selected",
        '#commands button[aria-pressed="true"]',
        '.tab[aria-selected="true"]',
        '.sec[aria-selected="true"]',
    ):
        assert selector in marked, selector
    # each is a state the script really sets
    assert '"selected"' in page_js and '"aria-pressed", "true"' in page_js


class _Headings:
    """The heading levels inside each tab panel of the page shell, in order."""

    def __init__(self, html: str) -> None:
        self.panels: dict[str, list[int]] = {}
        sections = re.finditer(
            r'<section id="([a-z-]+)" role="tabpanel".*?(?=<section id="[a-z-]+" role="tabpanel"|</main>)',
            html,
            flags=re.DOTALL,
        )
        for found in sections:
            self.panels[found.group(1)] = [
                int(h) for h in re.findall(r"<h([1-6])\b", found.group(0))
            ]


def test_each_tab_panel_starts_at_h2_and_skips_no_level() -> None:
    """a11y:F10: under the page's one H1, each panel's headings start at H2
    in the shell itself, before any script draws one, and go down one level
    at a time."""
    html = (_TEMPLATES / "page.html").read_text(encoding="utf-8")
    assert len(re.findall(r"<h1\b", html)) == 1
    panels = _Headings(html).panels
    # M18-03: Backups and Addons are views of their own.
    assert set(panels) == {
        "account-view",
        "character-view",
        "crew-view",
        "lookup-view",
        "practice-view",  # M22-20
        "economy-view",  # M25-35
        "backups-view",
        "addons-view",
        "live-view",  # M22-05
        "keybinds-view",  # M25-19
        "explorer-view",
        "gaps-view",
        "commands-view",
        "looks-view",
    }
    for name, levels in panels.items():
        assert levels and levels[0] == 2, (name, levels)
        for before, after in itertools.pairwise(levels):
            assert after <= before + 1, (name, levels)


def test_the_quality_word_is_drawn_beside_the_name() -> None:
    """a11y:F8: the quality is a visible word next to the gear name, from the
    record's own `quality`, not a hidden span or a tooltip. Since M18-05 it
    is in the slot's line above the name ("Head · Epic")."""
    page_js = (_TEMPLATES / "page.js").read_text(encoding="utf-8")
    line = page_js[page_js.index("function gearSlotLine(") : page_js.index("function emptyItem(")]
    assert "gear-slot" in line
    assert "slot.quality" in line
    assert "unseen(" not in line
    item = page_js[page_js.index("function gearItem(") : page_js.index("function gearDetail(")]
    assert "gearSlotLine(slot)" in item


# ─── the reflow at 320 CSS px, in a browser ──────────────────────────────────

# Opens the page at 320 CSS px in Chromium through Playwright, visits every
# tab in both colour schemes (a file picked, a command picked, a character's
# item opened), and prints per state the document's scrollWidth and
# clientWidth and the elements that stick out past the right edge.
_REFLOW_JS = r"""
"use strict";

// One server, and its link, per scheme.
const urls = { dark: process.argv[2], light: process.argv[3] };
let playwright;
try {
  playwright = require("playwright");
} catch (error) {
  console.log(JSON.stringify({ skip: "Playwright is not installed for Node: " + error.message }));
  process.exit(0);
}

async function measure(page, state) {
  return page.evaluate((name) => {
    const root = document.documentElement;
    const wide = [];
    for (const el of document.querySelectorAll("body *")) {
      const box = el.getBoundingClientRect();
      if (box.width && box.right > root.clientWidth + 0.5 && el.offsetParent !== null) {
        wide.push((el.id ? "#" + el.id : el.tagName.toLowerCase() + "." + el.className) + " right=" + Math.round(box.right));
      }
    }
    const detail = document.querySelector("#detail").getBoundingClientRect().width;
    return { state: name, scrollWidth: root.scrollWidth, clientWidth: root.clientWidth, detailWidth: detail, wide: wide.slice(0, 8) };
  }, state);
}

async function main() {
  let browser;
  try {
    browser = await playwright.chromium.launch();
  } catch (error) {
    console.log(JSON.stringify({ skip: "Chromium does not launch: " + String(error.message).split("\n")[0] }));
    return;
  }
  const out = [];
  const banner = [];
  const kbList = [];
  // M25-19: the Keybinds map at a narrow window is a list: every key one
  // under the other, at one left edge and one width.
  const kbShape = (page) => page.evaluate(() => {
    const keys = Array.from(document.querySelectorAll("#kb-map .kb-key"), (k) => k.getBoundingClientRect());
    return { keys: keys.length, lefts: [...new Set(keys.map((r) => Math.round(r.left)))].length,
      widths: [...new Set(keys.map((r) => Math.round(r.width)))].length,
      stacked: keys.every((r, i) => i === 0 || r.top >= keys[i - 1].bottom - 0.5) };
  });
  try {
    for (const scheme of ["dark", "light"]) {
      const context = await browser.newContext({ viewport: { width: 320, height: 800 }, colorScheme: scheme });
      const page = await context.newPage();
      await page.goto(urls[scheme]);
      // The Account tab opens first (M17-01): its cards, drawn (the table
      // under them is gone since M25-01).
      await page.waitForSelector("#char-cards .char-card", { timeout: 60000 });
      out.push(await measure(page, scheme + " account"));
      // M25-02: the install dialog, open on the roster, once it has said
      // what it found (a plan, or why not).
      await page.click("#char-cards .card-missing .link-button");
      await page.waitForFunction(() => document.querySelector("#addon-dialog-status").textContent.indexOf("…") < 0, null, { timeout: 60000 }).catch(() => {});
      out.push(await measure(page, scheme + " install dialog"));
      await page.click("#addon-dialog-close");

      // M18-03: Backups and Addons are sections of their own, and the
      // Advanced section holds Explorer, Gaps, Commands and Looks.
      await page.click("#sec-backups");
      out.push(await measure(page, scheme + " backups"));
      await page.click("#sec-addons");
      out.push(await measure(page, scheme + " addons"));

      await page.click("#sec-advanced");
      await page.click("#tab-explorer");
      await page.waitForSelector("#tree li", { timeout: 60000 });
      await page.locator("#tree .name").first().click();
      await page.waitForFunction(() => document.querySelector("#explain-facts").children.length > 0, null, { timeout: 60000 });
      out.push(await measure(page, scheme + " explorer"));

      await page.click("#tab-gaps");
      await page.waitForFunction(() => document.querySelector("#gaps-body").children.length > 0 || document.querySelector("#gaps-status").textContent, null, { timeout: 60000 });
      out.push(await measure(page, scheme + " gaps"));

      await page.click("#tab-commands");
      await page.waitForSelector("#commands button:enabled", { timeout: 60000 });
      await page.locator("#commands button:enabled").first().click();
      out.push(await measure(page, scheme + " commands"));

      await page.click("#sec-characters");
      await page.click("#tab-character");
      // The item's Details button (M21-04): its name is an outside link,
      // which a click would open.
      await page.waitForSelector("#char-gear .gear-more", { timeout: 60000 });
      await page.locator("#char-gear .gear-more").first().click();
      // The macros are drawn by a run of their own, after the gear (M16-53);
      // the keys only on the Keybinds tab since M25-07. The armory's line
      // under the gear (M25-07) is drawn from the saved profile the test
      // keeps: measure with it shown and its slot list open.
      await page.waitForFunction(() => document.querySelector("#char-macros").children.length > 0, null, { timeout: 60000 });
      await page.waitForFunction(() => !document.querySelector("#char-armory-diff").hidden && document.querySelector("#char-armory-diff-slots").children.length > 0, null, { timeout: 60000 });
      await page.evaluate(() => { document.querySelector("#char-armory-diff").open = true; });
      out.push(await measure(page, scheme + " character"));
      // M25-03: at 320 px the band sits under the art, whole, its mark framed.
      banner.push(await page.evaluate(() => {
        const box = (s) => document.querySelector(s).getBoundingClientRect();
        const [art, band, mark] = [box("#char-art"), box(".char-band"), box("#char-mark")];
        // M25-06: the paperdoll stacks into a list: every slot's row starts
        // at the same left edge, one under the other, and the figure is not shown.
        const rows = Array.from(document.querySelectorAll("#char-gear .doll .gear-row"), (r) => r.getBoundingClientRect());
        const figure = document.querySelector("#char-gear .doll-figure");
        return { artBottom: art.bottom, artWidth: art.width, bandTop: band.top, bandRight: band.right,
          markWidth: mark.width, markHeight: mark.height,
          dollRows: rows.length, dollLefts: [...new Set(rows.map((r) => Math.round(r.left)))].length,
          dollStacked: rows.every((r, i) => i === 0 || r.top >= rows[i - 1].bottom - 0.5),
          figureShown: figure ? getComputedStyle(figure).display !== "none" : null };
      }));
      // M23-12: Choose art, open (its level and slot pickers, its grid).
      if (await page.locator("#art-open").isVisible()) {
        await page.click("#art-open");
        await page.waitForSelector("#art-pick:not([hidden])", { timeout: 15000 }).catch(() => {});
        out.push(await measure(page, scheme + " choose art"));
      }
      await page.click("#sec-keybinds");
      await page.waitForFunction(() => document.querySelector("#char-keys").children.length > 0, null, { timeout: 60000 });
      await page.waitForSelector("#kb-map .kb-key", { timeout: 60000 });
      out.push(await measure(page, scheme + " keybinds"));
      kbList.push(await kbShape(page));
      // A key picked: its edit row under the list; a macro's editor open.
      await page.locator("#kb-map .kb-key").first().click();
      await page.click("#kb-macro-new");
      out.push(await measure(page, scheme + " keybinds edit"));

      await page.click("#sec-advanced");
      await page.click("#tab-looks");
      out.push(await measure(page, scheme + " looks"));
      await context.close();
    }
    // M23-10: under a faction each view is a padded pane; the Crew view (a
    // player's note row when the crew book has one) and the Commands form
    // still fit.
    const context = await browser.newContext({ viewport: { width: 320, height: 800 }, colorScheme: "dark" });
    const page = await context.newPage();
    await page.goto(urls.dark);
    await page.waitForSelector("#char-cards .char-card", { timeout: 60000 });
    await page.evaluate(() => { document.documentElement.dataset.faction = "horde"; });
    await page.click("#tab-crew");
    await page.waitForSelector("#crew-table .hub-open", { timeout: 15000 }).catch(() => {});
    const player = page.locator("#crew-table .hub-open");
    if (await player.count()) {
      await player.first().click();
      await page.waitForFunction(() => !document.querySelector("#crew-player").hidden, null, { timeout: 10000 }).catch(() => {});
    }
    out.push(await measure(page, "horde crew"));
    await page.click("#sec-advanced");
    await page.click("#tab-commands");
    await page.waitForSelector("#commands button:enabled", { timeout: 60000 });
    await page.locator("#commands button:enabled").first().click();
    out.push(await measure(page, "horde commands"));
    await context.close();
    // M25-19: at a wide window the same map is a keyboard, keys side by side.
    const wideContext = await browser.newContext({ viewport: { width: 1280, height: 900 }, colorScheme: "dark" });
    const wide = await wideContext.newPage();
    await wide.goto(urls.dark);
    await wide.waitForSelector("#char-cards .char-card", { timeout: 60000 });
    await wide.click("#sec-keybinds");
    await wide.waitForSelector("#kb-map .kb-key", { timeout: 60000 });
    kbList.push(await kbShape(wide));
    await wideContext.close();
  } finally {
    await browser.close();
  }
  console.log(JSON.stringify({ states: out, banner: banner, kbList: kbList }));
}

main().catch((error) => {
  console.log(JSON.stringify({ error: String(error && error.stack ? error.stack : error) }));
});
"""


def _save_armory(install: Path) -> None:
    """A saved armory profile for each two-part character of the captured
    install (M25-07), so the Character tab draws the armory's line under the
    gear. The capture's portal is "test", which names no region: the copy in
    `tmp_path` is set to "us" (constructed). The profile is the one the
    armory tests build from their constructed replies; its gear differs from
    the capture's, so the line has slots to list."""
    config = install / first_stage.FLAVOR / "WTF" / "Config.wtf"
    text = config.read_bytes()
    assert text.count(b'SET portal "test"') == 1
    config.write_bytes(text.replace(b'SET portal "test"', b'SET portal "us"'))
    labels = json.loads(_cli_json(["char", "list", "--json"]))["characters"]
    base = ui_bnet._profile()
    for label in {c["label"] for c in labels if "-" in c["label"]}:
        first, second = label.split("-", 1)
        profile = base.model_copy(update={"first_name": first, "second_name": second})
        bnet.save_profile(profile, {})


def _cli_json(args: list[str]) -> str:
    done = CliRunner().invoke(cli.app, args)
    assert done.exit_code == 0, done.output
    return done.stdout


def test_nothing_is_wider_than_a_320px_window(tmp_path: Path, install: Path, server: Any) -> None:
    """a11y:F6, designer:F11 (WCAG 1.4.10): at 320 CSS px, the width of a
    page at 400% zoom, no tab scrolls sideways (`scrollWidth ==
    clientWidth`), in either scheme. The page is the real server's, over the
    captured install the explorer tests use. Skipped unless Node can load
    Playwright and launch Chromium."""
    node = shutil.which("node")
    if node is None:
        no_browser("node is not on PATH")
    _save_armory(install)
    script = tmp_path / "m16-30-reflow.js"
    script.write_text(_REFLOW_JS, encoding="utf-8")
    # A second server for the second scheme, so each scheme has its own page.
    light = ui.make_server()
    thread = threading.Thread(target=light.serve_forever, args=(0.05,), daemon=True)
    thread.start()
    try:
        done = subprocess.run(
            [node, str(script), server.url, light.url],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=300,
            check=False,
        )
    finally:
        light.shutdown()
        light.server_close()
        thread.join(10)
    assert done.returncode == 0, done.stderr
    out: dict[str, Any] = json.loads(done.stdout.strip().splitlines()[-1])
    if "skip" in out:
        no_browser(out["skip"])
    assert "error" not in out, out["error"]
    states = out["states"]
    # Nine states per scheme since M18-03 (backups, addons and keybinds
    # added), two under a faction since M23-10, and Choose art open in each
    # scheme since M23-12, and the install dialog open in each since M25-02,
    # and Keybinds with a key picked and a macro's editor open since M25-19.
    assert len(states) == 26
    assert [s["state"] for s in states if s["state"].endswith(" choose art")] == [
        "dark choose art",
        "light choose art",
    ]
    wide = [s for s in states if s["scrollWidth"] != s["clientWidth"]]
    assert wide == [], wide
    assert all(s["clientWidth"] == 320 for s in states), states
    # The Commands form sits under the list at its full width, not in a
    # 40 px column beside it.
    commands = [s for s in states if s["state"].endswith(" commands")]
    assert len(commands) == 3 and all(s["detailWidth"] >= 250 for s in commands), commands
    # The character banner (M25-03), in either scheme: the band under the
    # art rather than over it, inside the window, and the mark a square.
    banner = out["banner"]
    assert len(banner) == 2, banner
    for b in banner:
        assert b["artWidth"] > 0 and b["bandTop"] >= b["artBottom"] - 0.5, b
        assert b["bandRight"] <= 320, b
        assert b["markWidth"] == b["markHeight"] == 56, b
        # The paperdoll (M25-06) is a list at 320 px: the capture's 19 slots,
        # one column, one under the other, and no figure.
        assert b["dollRows"] == 19 and b["dollLefts"] == 1 and b["dollStacked"] is True, b
        assert b["figureShown"] is False, b
    # M25-19: the keyboard map is a list at 320 px in either scheme (every
    # key at one left edge and one width, one under the other), and a
    # keyboard at 1280 px (keys side by side).
    *narrow, wide_map = out["kbList"]
    assert len(narrow) == 2, out["kbList"]
    for shape in narrow:
        assert shape["keys"] > 100 and shape["lefts"] == 1 and shape["widths"] == 1, shape
        assert shape["stacked"] is True, shape
    assert wide_map["keys"] == narrow[0]["keys"] and wide_map["lefts"] > 10, wide_map
    assert wide_map["stacked"] is False, wide_map


def test_constructed_a_container_ground_does_not_hang_on_another_rule() -> None:
    """`.jt-number` sits on the `.jt` box's ground. Giving `.toolbar select`
    (another rule that paints the same token) a text colour of its own takes
    that ground out of the chrome's shared surfaces, but `.jt-number` is
    still graded on it, as a child of `.jt`.

    M18-03: the companion sheet paints the `.jt` ground (`bar`) on the header
    too, a root of the chrome, so the real sheet can no longer take that
    ground out of the chrome; the same sheet shape is constructed here, with
    a ground only those two rules paint."""
    rules = _parse(
        ":root { color-scheme: dark; --ground: #0d1015; --sunk: #08090c; --text: #e7eaee;"
        " --number: #f4c15d; }"
        " html { background: var(--ground); }"
        " .parchment { background-color: var(--ground); color: var(--text); }"
        " .gear-row { background: var(--ground); color: var(--text); }"
        " .toolbar select { background: var(--sunk); }"
        " .jt { color: var(--text); background: var(--sunk); }"
        " .jt-number { color: var(--number); }"
    )
    scheme = _schemes(rules)["dark"]
    sunken = _colours("var(--sunk)", scheme)[0][0]
    changed = [
        Rule(r.media, r.selectors, {**r.decls, "color": "var(--text)"})
        if ".toolbar select" in r.selectors
        else r
        for r in rules
    ]
    assert sunken in _surfaces(rules, scheme)["chrome"]
    assert sunken not in _surfaces(changed, scheme)["chrome"]
    for version in (rules, changed):
        backs = {
            p.back
            for p in _text_pairs(version)
            if p.scheme == "dark" and p.selector == ".jt-number"
        }
        assert sunken in backs


def test_constructed_a_colour_only_state_is_graded_on_its_own_ground() -> None:
    """A state that sets only a text colour is graded on the ground its plain
    rule paints, in each scheme. `#run:disabled` paints its own ground
    (`bar`, as every disabled control does), so it is graded there; with that
    ground taken away, constructed, it is graded on the `accent` fill `#run`
    paints."""
    rules = _rules()
    run = next(r for r in rules if not r.media and "#run" in r.selectors)
    disabled = next(r for r in rules if not r.media and "#run:disabled" in r.selectors)
    assert disabled.decls["background"] == "var(--bar)"
    colour_only = Rule("", ("#run:disabled",), {"color": disabled.decls["color"]})
    constructed = [r for r in rules if r is not disabled] + [colour_only]
    for name, scheme in _schemes(rules).items():
        ground = _colours(run.decls["background"], scheme)[0][0]
        sunken = _colours("var(--bar)", scheme)[0][0]
        real = {
            p.back for p in _text_pairs(rules) if p.scheme == name and p.selector == "#run:disabled"
        }
        assert real == {sunken}, name
        backs = {
            p.back
            for p in _text_pairs(constructed)
            if p.scheme == name and p.selector == "#run:disabled"
        }
        assert ground in backs, name
