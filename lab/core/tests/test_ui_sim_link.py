"""The Character tab's Open in WoWSims link (M22-17), in Copy for WoWSims.

Driven under Node on the harness of `test_ui_sim_export.py` (that of
`test_ui_character_page.py`: HTML sinks throw, attributes outside a closed
set and navigation are trapped, requests outside the server's API are
recorded), with Node's own `URL` given to the page as a browser gives it,
fed what the real CLI printed through the real server for the two captures
side by side (`constructed`, L8, as that module says): the warlock's card is
opened, then Copy for WoWSims is clicked, and the report's `link` is drawn.

Cases labelled `constructed` replace the report's address with a hostile
one (another origin, a lookalike host, the bare origin the sim redirects
from, a userinfo form, `javascript:`, a form the URL parser would rewrite):
each must leave the link without an href and hidden, and say so. The page
opens nothing and requests nothing but its own `/api/run`; the CSP is
unchanged. Nothing reads or writes a real install.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest
import test_ui_account as hub_tab
import test_ui_character_page as page_tab
import test_ui_home as home_tab
import test_ui_sim_export as sim_tab

from wowlab_core import links, ui

both = page_tab.both
home = page_tab.home
server = page_tab.server
_TEMPLATES = Path(ui.__file__).resolve().parent / "templates"
# No game table is cached in the server's data folder, so the export has no
# talents and the link carries the gear only (`?i=g`): the page keeps its own.
PAGE = "https://www.wowsims.com/forever/warlock/dps/?i=g#"

_VIEW = r"""
ctx.URL = URL;
function simLinkView() {
  const open = ids["char-sim-open"];
  return {
    openHidden: open.hidden,
    href: typeof open.href === "string" ? open.href : null,
    hrefAttr: open.getAttribute("href"),
    openTitle: open.title,
    openNote: ids["char-sim-open-note"].textContent,
  };
}
"""

_STEPS = r"""
      } else if (step.simlink !== undefined) {
        const before = requests.length;
        if (step.simlink === "click") { ids["char-sim-button"].fire("click"); await tick(); }
        out.steps.push(Object.assign(simLinkView(), { newRequests: requests.slice(before) }));
"""


def _harness() -> str:
    text = sim_tab._harness()
    assert text.count(home_tab._ANCHOR) == 1 and text.count(home_tab._VIEW_ANCHOR) == 1
    text = text.replace(home_tab._VIEW_ANCHOR, _VIEW + home_tab._VIEW_ANCHOR, 1)
    return text.replace(home_tab._ANCHOR, _STEPS.lstrip("\n") + home_tab._ANCHOR, 1)


def _drive(folder: Path, scenario: dict[str, Any]) -> dict[str, Any]:
    original = hub_tab._harness
    hub_tab._harness = _harness
    try:
        return hub_tab._drive(folder, scenario)
    finally:
        hub_tab._harness = original


def _steps(out: dict[str, Any]) -> list[dict[str, Any]]:
    return [s for s in out["steps"] if "openHidden" in s]


def _with_link(server: Any, change: Any = None) -> dict[str, Any]:
    scenario = sim_tab._scenario(server, [{"simlink": "look"}, {"simlink": "click"}])
    if change is not None:
        report = sim_tab._report(scenario)
        change(report)
        sim_tab._sim_run(scenario)["stdout"] = json.dumps(report)
    return scenario


# ─── the markup ──────────────────────────────────────────────────────────────


def test_the_link_is_static_markup_in_the_panel_and_names_no_origin() -> None:
    page = (_TEMPLATES / "page.html").read_text(encoding="utf-8")
    panel = page.index('<div id="char-sim" class="char-sim" hidden>')
    link = page.index(
        '<a id="char-sim-open" class="dressing-link" target="_blank" '
        'rel="noopener noreferrer" hidden>Open in WoWSims</a>'
    )
    assert panel < page.index('<p id="char-sim-note"') < link < page.index("</div>", panel)
    script = (_TEMPLATES / "page.js").read_text(encoding="utf-8")
    assert script.count('const SIM_SITE = "wowsims";') == 1
    assert script.count("const checked = outsideAddress(given.url, SIM_SITE);") == 1
    assert script.count("pointLink(open, checked);") == 1
    assert script.index("outsideAddress(given.url, SIM_SITE)") < script.index(
        "pointLink(open, checked);"
    )
    assert "wowsims.com" not in page.lower() and "wowsims.com" not in script.lower()
    # One top-level declaration of each new name.
    for name in ("function clearSimLink(", "function drawSimLink(", "const SIM_SITE ="):
        assert script.count(name) == 1, name


def test_the_csp_is_unchanged_and_the_sim_is_on_the_allowlist(server: Any) -> None:
    csp = page_tab.first_stage._page(server).headers["Content-Security-Policy"]
    # M22-10: the picture hosts are in `img-src` only (test_ui_pictures.py).
    rest = re.sub(r"img-src [^;]*", "", csp)
    assert "wowsims" not in csp.lower() and "https:" not in rest
    assert "connect-src 'self'" in csp and "default-src 'none'" in csp
    served = page_tab.first_stage._send(server, "GET", "/api/commands").json()["link_origins"]
    assert served["wowsims"] == links.origins()["wowsims"] == "https://www.wowsims.com"


# ─── the link ────────────────────────────────────────────────────────────────


def test_a_click_draws_the_reports_address_and_note(
    server: Any, both: Path, tmp_path: Path
) -> None:
    scenario = _with_link(server)
    report = sim_tab._report(scenario)
    link = report["link"]
    assert link["url"].startswith(PAGE) and link["carries"] == ["gear"]
    assert "talents" in [x["what"] for x in link["left_out"]]
    out = _drive(tmp_path / "node", scenario)
    before, clicked = _steps(out)
    # Before the click: no link and no run of sim-export.
    assert before["openHidden"] is True and before["href"] is None
    assert clicked["openHidden"] is False
    assert clicked["href"] == link["url"]
    # The title names what the link carries: the gear only here.
    assert clicked["openTitle"] == "Opens WoWSims in a new tab with this character's gear"
    missing = "; ".join(f"{x['what']}: {x['why']}" for x in link["left_out"])
    assert clicked["openNote"] == f"{link['note']} Not in the link: {missing}."
    assert all(r["url"] == "/api/run" for r in clicked["newRequests"])
    sim_tab._only_api(out)


def test_no_link_shows_the_reason_constructed(server: Any, both: Path, tmp_path: Path) -> None:
    def change(report: dict[str, Any]) -> None:
        report["link"] = {"url": None, "why": "the export names no class the sim has<b>x</b>"}

    [_, clicked] = _steps(_drive(tmp_path / "node", _with_link(server, change)))
    assert clicked["openHidden"] is True and clicked["hrefAttr"] is None
    assert clicked["href"] is None
    assert clicked["openNote"] == (
        "No Open in WoWSims link: the export names no class the sim has<b>x</b>."
    )


@pytest.mark.parametrize(
    "url",
    [
        "https://evil.example/forever/warlock/dps/?i=gt#eNo=",
        "https://www.wowsims.com.evil.example/forever/warlock/dps/#eNo=",
        "https://wowsims.com/forever/warlock/dps/?i=gt#eNo=",  # the origin that redirects
        "http://www.wowsims.com/forever/warlock/dps/#eNo=",
        "https://user@www.wowsims.com/forever/warlock/dps/#eNo=",
        "javascript:alert(1)",
        "https://www.wowsims.com/forever/warlock/dps/?i=gt#e No=",  # rewritten by the parser
        "https://WWW.wowsims.com/forever/warlock/dps/#eNo=",  # rewritten by the parser
        "//www.wowsims.com/forever/",
    ],
    ids=lambda u: f"constructed: {u[:40]!r}",
)
def test_a_hostile_address_gets_no_href_constructed(
    server: Any, both: Path, tmp_path: Path, url: str
) -> None:
    def change(report: dict[str, Any]) -> None:
        report["link"]["url"] = url

    out = _drive(tmp_path / "node", _with_link(server, change))
    [_, clicked] = _steps(out)
    assert clicked["openHidden"] is True and clicked["hrefAttr"] is None
    assert clicked["href"] is None
    assert clicked["openNote"] == (
        "The WoWSims address in the report is not one this page links to, so no link is shown."
    )
    assert not out["traps"]


def test_a_link_of_another_shape_draws_nothing_constructed(
    server: Any, both: Path, tmp_path: Path
) -> None:
    for given in (None, "https://www.wowsims.com/", 5, [], {"url": 5}):

        def change(report: dict[str, Any], given: Any = given) -> None:
            report["link"] = given

        [_, clicked] = _steps(_drive(tmp_path / "node", _with_link(server, change)))
        assert clicked["openHidden"] is True and clicked["hrefAttr"] is None
        assert clicked["href"] is None
        assert clicked["openNote"] == ""
