"""The Character tab's SimulationCraft profile (M25-36).

Driven under Node with the harness of `test_ui_character_page.py` (HTML
sinks throw, attributes outside a closed set and navigation are trapped,
requests outside the server's API are recorded), fed what the real CLI
printed through the real server for the two captures side by side
(`constructed`, L8, as that module says): the warlock's card is opened,
then the button is clicked.

Cases labelled `constructed` edit the real `char simc` report before the
page reads it: hostile text in the profile and in what it leaves out, a
report of another shape, a failed run. The page must show each as text,
copy the profile exactly, and make no request but its own `/api/run`.
Nothing reads or writes a real install, and no simc runs.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import test_ui_account as hub_tab
import test_ui_character_page as page_tab
import test_ui_home as home_tab

from wowlab_core import ui

both = page_tab.both
home = page_tab.home
server = page_tab.server
PARAMS = page_tab.PARAMS
SIMC = ["char", "simc"]
RLO = chr(0x202E)  # a right-to-left override, written by its number
_TEMPLATES = Path(ui.__file__).resolve().parent / "templates"

_STEPS = r"""
      } else if (step.simc !== undefined) {
        const before = requests.length;
        if (step.simc === "click") { ids["char-simc-button"].fire("click"); await tick(); }
        if (step.simc === "copy") {
          const buttons = ids["char-simc-copy"].all().filter((e) => e.tagName === "button");
          if (!buttons.length) { out.steps.push({ missing: "copy" }); continue; }
          buttons[0].fire("click"); await tick();
        }
        out.steps.push(Object.assign(simcView(), { clipboard: clipboard.slice(), newRequests: requests.slice(before) }));
"""

_VIEW = r"""
function simcView() {
  const button = ids["char-simc-button"];
  return {
    simcButtonHidden: button.hidden,
    expanded: button.getAttribute("aria-expanded"),
    boxHidden: ids["char-simc"].hidden,
    status: ids["char-simc-status"].textContent,
    textHidden: ids["char-simc-text"].hidden,
    text: ids["char-simc-text"].textContent,
    copies: ids["char-simc-copy"].all().filter((e) => e.tagName === "button").length,
    leftHidden: ids["char-simc-left"].hidden,
    left: ids["char-simc-left"].all().filter((e) => e.tagName === "li").map((e) => e.textContent),
    note: ids["char-simc-note"].textContent,
  };
}
"""


def _harness() -> str:
    text = page_tab._harness()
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


def _scenario(server: Any, steps: list[dict[str, Any]]) -> dict[str, Any]:
    scenario = page_tab._scenario(server, steps)
    scenario["runs"].append(hub_tab._run_of(server, SIMC, PARAMS))
    return scenario


def _simc_run(scenario: dict[str, Any]) -> dict[str, Any]:
    [run] = [r for r in scenario["runs"] if r["command"] == SIMC]
    return run


def _report(scenario: dict[str, Any]) -> dict[str, Any]:
    report: dict[str, Any] = json.loads(_simc_run(scenario)["stdout"])
    return report


def _only_api(out: dict[str, Any]) -> list[dict[str, Any]]:
    """Every request went to the server's own API; the run bodies."""
    bodies = []
    for request in out["requests"]:
        assert request["url"].startswith(("/api/commands", "/api/run")), request
        if request["body"] is not None:
            bodies.append(request["body"])
    return bodies


def _steps(out: dict[str, Any]) -> list[dict[str, Any]]:
    return [s for s in out["steps"] if "simcButtonHidden" in s]


# ─── the markup ──────────────────────────────────────────────────────────────


def test_the_button_and_panel_are_static_markup() -> None:
    page = (_TEMPLATES / "page.html").read_text(encoding="utf-8")
    assert (
        '<button id="char-simc-button" class="sim-button" type="button" '
        'aria-controls="char-simc" aria-expanded="false" hidden>SimulationCraft profile</button>'
    ) in page
    assert '<div id="char-simc" class="char-sim" hidden>' in page
    assert '<pre id="char-simc-text" class="sim-text" tabindex="0" hidden></pre>' in page
    # No link and no address: the profile is shown to copy.
    assert "simulationcraft.org" not in page.lower()
    assert "[verify]" not in page


# ─── the profile ─────────────────────────────────────────────────────────────


def test_a_click_runs_char_simc_and_shows_the_profile_to_copy(
    server: Any, both: Path, tmp_path: Path
) -> None:
    scenario = _scenario(server, [{"simc": "look"}, {"simc": "click"}, {"simc": "copy"}])
    assert _simc_run(scenario)["exit_code"] == 0
    profile = _report(scenario)["profile"]
    assert profile["text"].split("\n")[2].startswith("warlock=")
    out = _drive(tmp_path / "node", scenario)
    shown, clicked, copied = _steps(out)
    # Before the click: the button only, and no run of char simc.
    assert shown["simcButtonHidden"] is False and shown["boxHidden"] is True
    assert shown["expanded"] != "true"
    bodies = _only_api(out)
    assert [b for b in bodies if b["command"] == SIMC] == [{"command": SIMC, "params": PARAMS}]
    assert clicked["newRequests"] and all(r["url"] == "/api/run" for r in clicked["newRequests"])
    assert clicked["boxHidden"] is False and clicked["expanded"] == "true"
    assert clicked["status"] == "The character as a SimulationCraft profile for simc-forever:"
    # Line by line: the profile's own line feeds are kept.
    assert clicked["textHidden"] is False and clicked["text"] == profile["text"]
    assert clicked["copies"] == 1
    assert clicked["left"] == [f"Left out: {x['what']}: {x['why']}" for x in profile["left_out"]]
    assert clicked["leftHidden"] is (not profile["left_out"])
    # The report's own note, word for word: simc-forever is built by the
    # player, and some class models are early.
    assert clicked["note"] == profile["note"]
    assert "you build it yourself" in profile["note"]
    assert "some of its class models are early" in profile["note"]
    assert "[verify]" not in clicked["note"] and "[verify]" not in clicked["status"]
    # Copy puts the profile on the clipboard exactly, and asks for nothing.
    assert copied["clipboard"] == [profile["text"]]
    assert copied["newRequests"] == []


def test_a_hostile_profile_is_text_and_copied_exactly_constructed(
    server: Any, both: Path, tmp_path: Path
) -> None:
    scenario = _scenario(server, [{"simc": "click"}, {"simc": "copy"}])
    report = _report(scenario)
    hostile = 'warlock="<img src=x onerror=alert(1)>"\n' + RLO + "</pre><script>"
    report["profile"]["text"] = hostile
    report["profile"]["note"] = "<script>alert(1)</script>" + RLO
    report["profile"]["left_out"] = [
        {"what": "<b>race</b>", "why": "javascript:alert(1)"},
        {"what": 5, "why": "not a string"},
        "not an object",
    ]
    _simc_run(scenario)["stdout"] = json.dumps(report)
    out = _drive(tmp_path / "node", scenario)
    clicked, copied = _steps(out)
    assert clicked["text"] == hostile.replace(RLO, "⟨U+202E⟩")
    assert clicked["left"] == ["Left out: <b>race</b>: javascript:alert(1)"]
    assert clicked["note"] == "<script>alert(1)</script>⟨U+202E⟩"
    assert copied["clipboard"] == [hostile]
    assert not out["traps"]
    _only_api(out)


def test_a_report_of_another_shape_shows_no_text_constructed(
    server: Any, both: Path, tmp_path: Path
) -> None:
    scenario = _scenario(server, [{"simc": "click"}])
    for stdout in (
        '{"profile": {"text": 5}}',
        '{"profile": null}',
        "[]",
        '{"profile": {"text": ""}}',
    ):
        _simc_run(scenario)["stdout"] = stdout
        [clicked] = _steps(_drive(tmp_path / "node", scenario))
        assert clicked["textHidden"] is True and clicked["copies"] == 0
        assert clicked["status"] == "wowlab char simc printed something this page does not know."


def test_a_failed_run_shows_the_clis_words_constructed(
    server: Any, both: Path, tmp_path: Path
) -> None:
    scenario = _scenario(server, [{"simc": "click"}])
    run = _simc_run(scenario)
    run.update(exit_code=1, stdout="", stderr="no profile: simc needs the class")
    [clicked] = _steps(_drive(tmp_path / "node", scenario))
    assert clicked["status"] == "no profile: simc needs the class"
    assert clicked["textHidden"] is True and clicked["copies"] == 0


def test_the_page_never_passes_out() -> None:
    script = (_TEMPLATES / "page.js").read_text(encoding="utf-8")
    assert script.count('runJson(["char", "simc"], params)') == 1
    assert re.search(r'"simc"[^\n]*\bout\b', script) is None
    assert ui._REFUSED_PARAMS[("char", "simc")]["out"][0] is False
