"""The Character page's Ask an assistant (M25-20, ADR-0032 stage one): the
advice packet with a Copy button, and a drop target for the proposal.

Driven under Node with the harness of `test_ui_character_page.py` (HTML
sinks throw, attributes outside a closed set and navigation are trapped,
requests outside the server's API are recorded), fed what the real CLI
printed through the real server for the two captures side by side
(`constructed`, L8, as that module says): the warlock's card is opened, the
button clicked, the packet copied, then a proposal file dropped (or chosen
with the file picker). The page must read the dropped file's text and pass
it as `char proposal`'s TEXT argument with the character's own
parameters, never a path, and show the verdict in the report's words.

Cases labelled `constructed` are proposals written by the tests, hostile
text in a report, a file over the page's limit and a failed run. Nothing
reads or writes a real install; the server's runs write the packet into
the data folder the fixtures redirect.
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
ADVISE = ["char", "advise"]
CHECK = ["char", "proposal"]
NAME = PARAMS["character"].split("/")[1]
GOOD = (
    f'character = "{NAME}"\n\n[[change]]\nop = "bind"\nkey = "SHIFT-9"\ncommand = "ACTIONBUTTON8"\n'
)
BAD = (
    f'character = "{NAME}"\n\n[[change]]\nop = "bind"\nkey = "SHIFT-9"\ncommand = "NOSUCH"\n\n'
    '[[change]]\nop = "unbind"\nkey = "CTRL-ALT-X"\n'
)
RLO = chr(0x202E)
_TEMPLATES = Path(ui.__file__).resolve().parent / "templates"

_STEPS = r"""
      } else if (step.advise !== undefined) {
        const before = requests.length;
        const raw = step.file_bytes !== undefined ? Uint8Array.from(step.file_bytes) : new TextEncoder().encode(step.file_text);
        const fake = () => ({ name: step.file_name, size: step.file_size === undefined ? raw.length : step.file_size,
          arrayBuffer: async () => { if (step.file_unreadable) throw new Error("NotReadableError"); return raw.slice().buffer; } });
        if (step.advise === "click") { ids["char-advise-button"].fire("click"); await tick(); }
        if (step.advise === "copy") {
          const buttons = ids["char-advise-copy"].all().filter((e) => e.tagName === "button");
          if (!buttons.length) { out.steps.push({ missing: "copy" }); continue; }
          buttons[0].fire("click"); await tick();
        }
        if (step.advise === "drop") {
          ids["char-advise-drop"].dispatchEvent({ type: "dragover" });
          ids["char-advise-drop"].dispatchEvent({ type: "drop", dataTransfer: { files: [fake()] } });
          await tick();
        }
        if (step.advise === "pick") {
          ids["char-advise-file"].files = [fake()];
          ids["char-advise-file"].fire("change"); await tick();
        }
        out.steps.push(Object.assign(adviseView(), { clipboard: clipboard.slice(), newRequests: requests.slice(before) }));
"""

_VIEW = r"""
ctx.TextDecoder = TextDecoder;
function adviseView() {
  const button = ids["char-advise-button"];
  const result = ids["char-advise-result"];
  return {
    buttonHidden: button.hidden,
    expanded: button.getAttribute("aria-expanded"),
    boxHidden: ids["char-advise"].hidden,
    status: ids["char-advise-status"].textContent,
    statusError: ids["char-advise-status"].classList.contains("error"),
    statusRole: ids["char-advise-status"].getAttribute("role"),
    charStatus: ids["char-status"].textContent,
    textHidden: ids["char-advise-text"].hidden,
    text: ids["char-advise-text"].textContent,
    copies: ids["char-advise-copy"].all().filter((e) => e.tagName === "button").length,
    dropHidden: ids["char-advise-drop"].hidden,
    lead: result.all().filter((e) => e.tagName === "p").map((e) => e.textContent),
    items: result.all().filter((e) => e.tagName === "li").map((e) => e.textContent),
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


def _scenario(server: Any, steps: list[dict[str, Any]], *texts: str) -> dict[str, Any]:
    scenario = page_tab._scenario(server, steps)
    scenario["runs"].append(hub_tab._run_of(server, ADVISE, PARAMS))
    for text in texts:
        scenario["runs"].append(hub_tab._run_of(server, CHECK, {"text": text, **PARAMS}))
    return scenario


def _runs(scenario: dict[str, Any], command: list[str]) -> list[dict[str, Any]]:
    return [r for r in scenario["runs"] if r["command"] == command]


def _steps(out: dict[str, Any]) -> list[dict[str, Any]]:
    return [s for s in out["steps"] if "buttonHidden" in s]


def _bodies(out: dict[str, Any]) -> list[dict[str, Any]]:
    """Every request went to the server's own API; the run bodies."""
    bodies = []
    for request in out["requests"]:
        assert request["url"].startswith(("/api/commands", "/api/run")), request
        if request["body"] is not None:
            bodies.append(request["body"])
    return bodies


# ─── the markup ──────────────────────────────────────────────────────────────


def test_the_button_and_drop_target_are_static_markup() -> None:
    page = (_TEMPLATES / "page.html").read_text(encoding="utf-8")
    assert (
        '<button id="char-advise-button" class="sim-button" type="button" '
        'aria-controls="char-advise" aria-expanded="false" hidden>Ask an assistant</button>'
    ) in page
    assert '<div id="char-advise-drop" class="advise-drop" hidden>' in page
    assert '<input id="char-advise-file" type="file" accept=".toml,.txt,text/plain">' in page
    # Not a live region: the verdict's first line is said on the tab's
    # status line, the tab's only one (test_ui_character_panels).
    assert '<div id="char-advise-result" class="advise-result"></div>' in page
    # No form: the file never leaves the page but as a run's text argument.
    assert not re.search(r"<form\b", page)


# ─── the packet and its copy ─────────────────────────────────────────────────


def test_a_click_writes_the_packet_and_copy_copies_it_exactly(
    server: Any, both: Path, tmp_path: Path
) -> None:
    scenario = _scenario(server, [{"advise": "look"}, {"advise": "click"}, {"advise": "copy"}])
    [run] = _runs(scenario, ADVISE)
    assert run["exit_code"] == 0, run["stderr"]
    report = json.loads(run["stdout"])
    assert report["text"].startswith("# wowlab advice packet (format 1)\n")
    out = _drive(tmp_path / "node", scenario)
    shown, clicked, copied = _steps(out)
    # Before the click: the button only, nothing run.
    assert shown["buttonHidden"] is False and shown["boxHidden"] is True
    assert shown["dropHidden"] is True
    assert [b for b in _bodies(out) if b["command"] == ADVISE] == [
        {"command": ADVISE, "params": PARAMS}
    ]
    assert clicked["boxHidden"] is False and clicked["expanded"] == "true"
    assert clicked["status"].startswith("Copy this packet and give it to the assistant you use")
    assert "wowlab sends it nowhere" in clicked["status"]
    assert clicked["textHidden"] is False and clicked["text"] == report["text"]
    assert clicked["copies"] == 1 and clicked["dropHidden"] is False
    assert copied["clipboard"] == [report["text"]]
    assert copied["newRequests"] == []
    assert not out["traps"]


def test_a_hostile_packet_is_text_and_copied_exactly_constructed(
    server: Any, both: Path, tmp_path: Path
) -> None:
    scenario = _scenario(server, [{"advise": "click"}, {"advise": "copy"}])
    [run] = _runs(scenario, ADVISE)
    report = json.loads(run["stdout"])
    hostile = "<img src=x onerror=alert(1)>" + RLO + "</pre><script>"
    report["text"] = hostile
    run["stdout"] = json.dumps(report)
    out = _drive(tmp_path / "node", scenario)
    clicked, copied = _steps(out)
    assert clicked["text"] == hostile.replace(RLO, "⟨U+202E⟩")
    assert copied["clipboard"] == [hostile]
    assert not out["traps"]


def test_a_failed_or_strange_run_shows_words_and_no_drop_target_constructed(
    server: Any, both: Path, tmp_path: Path
) -> None:
    scenario = _scenario(server, [{"advise": "click"}])
    [run] = _runs(scenario, ADVISE)
    run.update(exit_code=1, stdout="", stderr="no WowLab.lua in that folder")
    [clicked] = _steps(_drive(tmp_path / "node", scenario))
    assert clicked["status"] == "no WowLab.lua in that folder"
    assert clicked["dropHidden"] is True and clicked["copies"] == 0
    for stdout in ('{"text": 5}', "[]", '{"text": ""}'):
        run.update(exit_code=0, stdout=stdout, stderr="")
        [clicked] = _steps(_drive(tmp_path / "node", scenario))
        assert clicked["status"] == "wowlab char advise printed something this page does not know."
        assert clicked["dropHidden"] is True and clicked["textHidden"] is True


def test_a_failed_runs_line_is_styled_as_an_error_constructed(
    server: Any, both: Path, tmp_path: Path
) -> None:
    """M25-52: the packet's error line carries the `error` class the page
    paints in the error colour, and loses it on the next good run; it is
    still no live region (the tab's one is char-status)."""
    css = (_TEMPLATES / "page.css").read_text(encoding="utf-8")
    assert "#char-advise-status.error { color: var(--ruin); }" in css
    scenario = _scenario(server, [{"advise": "click"}])
    [run] = _runs(scenario, ADVISE)
    good = dict(run)
    run.update(exit_code=1, stdout="", stderr="no WowLab.lua in that folder")
    [failed] = _steps(_drive(tmp_path / "failed", scenario))
    assert failed["status"] == "no WowLab.lua in that folder"
    assert failed["statusError"] is True and failed["statusRole"] is None
    run.update(exit_code=0, stdout='{"text": 5}', stderr="")
    [strange] = _steps(_drive(tmp_path / "strange", scenario))
    assert strange["statusError"] is True
    run.update(good)
    [clicked] = _steps(_drive(tmp_path / "good", scenario))
    assert clicked["status"].startswith("Copy this packet")
    assert clicked["statusError"] is False and clicked["statusRole"] is None


# ─── the drop target ─────────────────────────────────────────────────────────


def test_a_dropped_proposal_is_checked_as_text_and_passes(
    server: Any, both: Path, tmp_path: Path
) -> None:
    steps = [{"advise": "click"}, {"advise": "drop", "file_name": "plan.toml", "file_text": GOOD}]
    scenario = _scenario(server, steps, GOOD)
    [check] = _runs(scenario, CHECK)
    assert check["exit_code"] == 0, check["stderr"]
    out = _drive(tmp_path / "node", scenario)
    _, dropped = _steps(out)
    # The file's text, as the command's TEXT argument, with the character's
    # own parameters; never a path or `file`.
    sent = [b for b in _bodies(out) if b["command"] == CHECK]
    assert sent == [{"command": CHECK, "params": {"text": GOOD, **PARAMS}}]
    assert "file" not in sent[0]["params"]
    assert dropped["lead"] == ["plan.toml passes: 1 change. Nothing is planned or written yet."]
    # Said on the tab's one status line too; the panel is not a live region.
    assert dropped["charStatus"] == dropped["lead"][0]
    assert dropped["items"] == ["bind: key SHIFT-9, command ACTIONBUTTON8"]
    assert not out["traps"]


def test_a_refused_proposal_lists_every_reason_constructed(
    server: Any, both: Path, tmp_path: Path
) -> None:
    steps = [{"advise": "click"}, {"advise": "pick", "file_name": "plan.toml", "file_text": BAD}]
    scenario = _scenario(server, steps, BAD)
    [check] = _runs(scenario, CHECK)
    assert check["exit_code"] == 1
    reasons = json.loads(check["stdout"])["reasons"]
    out = _drive(tmp_path / "node", scenario)
    _, picked = _steps(out)
    assert picked["lead"] == [f"plan.toml is refused: {len(reasons)} reasons. Nothing is planned."]
    assert len(reasons) == 2
    assert picked["items"] == [
        f"{r['rule']} (change {r['change'] + 1}): {r['detail']}" for r in reasons
    ]
    assert {r["rule"] for r in reasons} == {"command", "key"}


def test_a_file_over_the_limit_is_not_read_or_sent_constructed(
    server: Any, both: Path, tmp_path: Path
) -> None:
    steps = [
        {"advise": "click"},
        {"advise": "drop", "file_name": "big.toml", "file_text": "x", "file_size": 30001},
    ]
    out = _drive(tmp_path / "node", _scenario(server, steps))
    _, dropped = _steps(out)
    assert dropped["newRequests"] == []
    assert dropped["lead"] == [
        "big.toml is larger than the page passes on (30000 bytes). Check it in a terminal "
        "with wowlab char proposal --file."
    ]


def test_an_unreadable_file_and_a_hostile_report_are_words_constructed(
    server: Any, both: Path, tmp_path: Path
) -> None:
    steps = [
        {"advise": "click"},
        {
            "advise": "drop",
            "file_name": "x" + RLO + ".toml",
            "file_text": GOOD,
            "file_unreadable": True,
        },
        {"advise": "drop", "file_name": "plan.toml", "file_text": GOOD},
    ]
    scenario = _scenario(server, steps, GOOD)
    [check] = _runs(scenario, CHECK)
    report = json.loads(check["stdout"])
    report["changes"] = [{"op": "<b>bind</b>", "fields": {"key": RLO + "<script>", "n": 5}}, "x"]
    check["stdout"] = json.dumps(report)
    out = _drive(tmp_path / "node", scenario)
    _, unreadable, hostile = _steps(out)
    assert unreadable["lead"] == ["x⟨U+202E⟩.toml could not be read."]
    assert unreadable["newRequests"] == []
    assert hostile["items"] == ["<b>bind</b>: key ⟨U+202E⟩<script>"]
    assert not out["traps"]


def test_a_file_that_is_not_utf8_is_refused_on_the_page_constructed(
    server: Any, both: Path, tmp_path: Path
) -> None:
    """The page decodes strictly, as the command reads a file: a byte that
    is not UTF-8 is never replaced, and nothing is sent."""
    raw = [*GOOD.encode("utf-8"), 0xFF, 0xFE]
    steps = [
        {"advise": "click"},
        {"advise": "drop", "file_name": "plan.toml", "file_bytes": raw},
    ]
    out = _drive(tmp_path / "node", _scenario(server, steps))
    _, dropped = _steps(out)
    assert dropped["lead"] == ["plan.toml is not UTF-8 text, so it is not a proposal."]
    assert dropped["newRequests"] == []
    assert not out["traps"]


def test_a_failed_check_shows_the_clis_words_constructed(
    server: Any, both: Path, tmp_path: Path
) -> None:
    steps = [{"advise": "click"}, {"advise": "drop", "file_name": "plan.toml", "file_text": GOOD}]
    scenario = _scenario(server, steps, GOOD)
    [check] = _runs(scenario, CHECK)
    check.update(exit_code=2, stdout="", stderr="no character folder 'x'")
    _, dropped = _steps(_drive(tmp_path / "node", scenario))
    assert dropped["lead"] == ["no character folder 'x'"]


def test_the_server_refuses_file_on_check_proposal(server: Any) -> None:
    reply = page_tab.first_stage._run(server, CHECK, {"file": "/etc/hosts", **PARAMS})
    assert reply.status == 403
