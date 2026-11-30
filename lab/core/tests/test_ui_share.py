"""The Addons view's Share strings panel (M22-19): the page's view over
`wowlab share show|diff|save`.

The shell and the panel's own section of `page.js` (from its heading to the
next section's) are read from the shipped templates. The page is then
driven under Node with the harness of `test_ui_account.py`, fed what the
real CLI printed through the real server for each run it makes. Every
share string is CONSTRUCTED by `_share_build.py` (L8: no addon's string is
copied); the install is that module's two captures side by side. Nothing
reads or writes a real install: `share save` writes into the test's
redirected data folder. What the commands report is graded in
`test_sharestring.py` and `test_cli_share.py`.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import test_ui_account as hub_tab
from _share_build import elvui, grip_cvar
from test_ui_explorer import IMG, RLO

both = hub_tab.both
home = hub_tab.home
server = hub_tab.server
no_env_flavor = hub_tab.no_env_flavor

BETA = hub_tab.BETA
FOREVER = hub_tab.FOREVER
ROWS = 2000

_TEMPLATES = Path(__file__).resolve().parents[1] / "src" / "wowlab_core" / "ui" / "templates"
_HTML = (_TEMPLATES / "page.html").read_text(encoding="utf-8")
_JS = (_TEMPLATES / "page.js").read_text(encoding="utf-8")


def _section() -> str:
    start = _JS.index("// ─── share strings (M22-19) ───")
    return _JS[start : _JS.index("  // ─── ", start + 10)]


def _panel() -> str:
    start = _HTML.index('<div id="share" class="panel share"')
    return _HTML[start : _HTML.index('<details class="about">', start)]


# ─── the shell and the script, read ──────────────────────────────────────────


def test_the_panel_sits_in_the_addons_view() -> None:
    view = _HTML[_HTML.index('<section id="addons-view"') : _HTML.index('<section id="live-view"')]
    assert view.index('id="sources"') < view.index('id="share"') < view.index('class="about"')
    panel = _panel()
    assert '<h3 id="share-heading">Share strings</h3>' in panel
    assert '<p id="share-status" role="status"></p>' in panel
    assert '<textarea id="share-text"' in panel and '<textarea id="share-other"' in panel
    assert '<button id="share-config" type="button" hidden>' in panel
    assert "a sealed GSE sequence is never decrypted" in panel


def test_it_runs_only_the_three_share_commands() -> None:
    section = _section()
    used = {
        tuple(json.loads("[" + inside + "]"))
        for inside in re.findall(r"runJson\(\[([^\]]*)\]", section)
    }
    assert used == {("share", "show"), ("share", "diff"), ("share", "save")}
    # The string is the command's argument; `--file` is never sent.
    assert "file:" not in section and "file =" not in section
    ids = set(re.findall(r'byId\("(share-[a-z-]+)"\)', section))
    assert ids and all(f'id="{i}"' in _HTML for i in ids)
    outside = _JS.replace(section, "")
    assert not re.search(r'byId\("share-', outside)


def test_what_a_string_holds_reaches_the_page_only_as_text() -> None:
    section = _section()
    for unsafe in (
        "innerHTML",
        "outerHTML",
        "insertAdjacentHTML",
        "document.write",
        ".href",
        "setAttribute",
        "eval(",
        "Function(",
    ):
        assert unsafe not in section, unsafe
    assert "visible(" in section


# ─── driven ──────────────────────────────────────────────────────────────────

_HUB_HARNESS = hub_tab._harness

_VIEW = r"""
function shareView() {
  const box = ids["share-result"];
  return {
    cells: box.all().filter((e) => e.tagName === "td").map((e) => e.textContent),
    said: box.all().filter((e) => e.tagName === "p").map((e) => e.textContent),
    facts: box.all().filter((e) => e.tagName === "li").map((e) => e.textContent),
    status: ids["share-status"].textContent,
    statusRole: ids["share-status"].getAttribute("role"),
    configHidden: ids["share-config"].hidden,
  };
}
"""

_STEPS = r"""
      } else if (step.share_text !== undefined) {
        ids["share-text"].value = step.share_text; ids["share-text"].fire("input");
        if (step.share_other !== undefined) ids["share-other"].value = step.share_other;
        out.steps.push({ share: shareView() });
      } else if (step.share_click !== undefined) {
        const before = requests.length;
        ids[step.share_click].fire("click");
        for (let n = 0; n < 5; n++) await tick();
        out.steps.push({ share: shareView(), newRequests: requests.slice(before) });
"""


def _harness() -> str:
    text = _HUB_HARNESS()
    assert text.count(hub_tab._ANCHOR) == 1 and text.count(hub_tab._VIEW_ANCHOR) == 1
    text = text.replace(hub_tab._VIEW_ANCHOR, _VIEW + hub_tab._VIEW_ANCHOR, 1)
    return text.replace(hub_tab._ANCHOR, _STEPS.lstrip("\n") + hub_tab._ANCHOR, 1)


def _drive(folder: Path, scenario: dict[str, Any]) -> dict[str, Any]:
    original = hub_tab._harness
    hub_tab._harness = _harness
    try:
        return hub_tab._drive(folder, scenario)
    finally:
        hub_tab._harness = original


def _scenario(
    server: Any, steps: list[dict[str, Any]], runs: list[tuple[list[str], dict[str, Any]]]
) -> dict[str, Any]:
    scenario = hub_tab._scenario(server, steps)
    for command, params in runs:
        scenario["runs"].append(hub_tab._run_of(server, command, params))
    return scenario


def _share_bodies(step: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        r["body"]
        for r in step["newRequests"]
        if r["body"] is not None and r["body"]["command"][0] == "share"
    ]


def _with_flavors(params: dict[str, Any]) -> list[dict[str, Any]]:
    """`params`, and with each flavor the header may pick: a command that
    declares --flavor gets the picked one."""
    return [params, *(dict(params, flavor=f) for f in (BETA, FOREVER))]


def test_show_draws_the_values_as_text_constructed(server: Any, both: Path, tmp_path: Path) -> None:
    hostile = IMG + RLO + "x"
    text = elvui({"general": {"fontSize": 12, "name": hostile}}, "profile", "Main")
    params = {"string": text, "rows": ROWS}
    scenario = _scenario(
        server,
        [{"share_text": "  " + text + "\n"}, {"share_click": "share-show"}],
        [(["share", "show"], params)],
    )
    out = _drive(tmp_path / "node", scenario)
    _, shown = out["steps"]
    assert _share_bodies(shown) == [{"command": ["share", "show"], "params": params}]
    view = shown["share"]
    assert view["status"] == "" and view["statusRole"] == "status"
    assert view["said"][0] == 'An ElvUI export of the profile "Main": 2 values.'
    assert view["facts"] == ["holds: profile", "profile: Main"]
    assert view["cells"] == [
        "general.fontSize",
        "12",
        "general.name",
        "“" + IMG + "⟨U+202E⟩x”",
    ]
    assert view["configHidden"] is True


def test_a_sealed_string_says_protected_and_a_refusal_is_an_alert_constructed(
    server: Any, both: Path, tmp_path: Path
) -> None:
    sealed = "!GSE3!+QUJDRA=="
    bad = "!E2!@@@@"
    scenario = _scenario(
        server,
        [
            {"share_text": sealed},
            {"share_click": "share-show"},
            {"share_text": bad},
            {"share_click": "share-show"},
        ],
        [
            (["share", "show"], {"string": sealed, "rows": ROWS}),
            (["share", "show"], {"string": bad, "rows": ROWS}),
        ],
    )
    out = _drive(tmp_path / "node", scenario)
    shown, refused = out["steps"][1]["share"], out["steps"][3]["share"]
    assert shown["said"] == ["A GSE sequence sealed by gse.tools: protected content, not shown."]
    assert shown["cells"] == []
    assert refused["statusRole"] == "alert"
    assert "not base64" in refused["status"]


def test_compare_two_strings_and_a_cvar_profile_with_config_constructed(
    server: Any, both: Path, tmp_path: Path
) -> None:
    first = elvui({"a": 1, "b": 2})
    second = elvui({"a": 1, "b": 3})
    profile = grip_cvar({"lodObjectCullSize": 14, "nameplateMaxDistance": 41}, label="Mine")
    diff = {"strings": [first, second], "rows": ROWS}
    config = {"strings": [profile], "config": True, "rows": ROWS}
    runs = [(["share", "diff"], p) for p in (*_with_flavors(diff), *_with_flavors(config)[1:])]
    runs.append((["share", "show"], {"string": profile, "rows": ROWS}))
    scenario = _scenario(
        server,
        [
            {"share_text": first, "share_other": second},
            {"share_click": "share-diff"},
            {"share_text": profile},
            {"share_click": "share-show"},
            {"share_click": "share-config"},
        ],
        runs,
    )
    # This harness holds no tree, so the header's flavor picker stays empty
    # and a run gets no --flavor from it; on this two-flavor install the CLI
    # would ask for one. The reply for the run the page sends is the
    # launch flavor's, as the real CLI printed it (the pairing is constructed).
    [launch] = [
        r
        for r in scenario["runs"]
        if r["command"] == ["share", "diff"] and r["params"] == dict(config, flavor=FOREVER)
    ]
    assert launch["exit_code"] == 0, launch["stderr"]
    scenario["runs"].append(dict(launch, params=config))
    out = _drive(tmp_path / "node", scenario)
    compared, _, shown, against = out["steps"][1:]
    [sent] = _share_bodies(compared)
    assert sent["command"] == ["share", "diff"]
    assert {k: v for k, v in sent["params"].items() if k != "flavor"} == diff
    assert compared["share"]["said"] == ["The second string differs from the first in 1 value."]
    assert compared["share"]["cells"] == ["b", "changed", "2", "3"]
    # Shown, a CVar profile offers the comparison with Config.wtf.
    assert shown["share"]["configHidden"] is False
    [sent] = _share_bodies(against)
    assert {k: v for k, v in sent["params"].items() if k != "flavor"} == config
    cells = against["share"]["cells"]
    # The launch capture's Config.wtf sets 17 (line 8) and no nameplateMaxDistance.
    assert cells[:4] == ["lodObjectCullSize", "14", "17", "different"]
    assert cells[4:] == ["nameplateMaxDistance", "41", "", "not set"]
    assert against["share"]["statusRole"] == "status"


def test_keep_a_copy_saves_into_wowlabs_data_folder_constructed(
    server: Any, both: Path, home: Path, tmp_path: Path
) -> None:
    text = elvui({"a": 1}, "global", None)
    scenario = _scenario(
        server,
        [{"share_text": text}, {"share_click": "share-save"}],
        [(["share", "save"], {"string": text})],
    )
    out = _drive(tmp_path / "node", scenario)
    saved = out["steps"][1]
    assert _share_bodies(saved) == [{"command": ["share", "save"], "params": {"string": text}}]
    assert saved["share"]["status"].startswith("Saved: ")
    kept = list(home.rglob("*-elvui-*.txt"))
    assert len(kept) == 1 and kept[0].parent.name == "shares"
    assert not list(both.rglob("*.txt.tmp")) and not list(both.rglob("*-elvui-*.txt"))


def test_too_long_or_empty_sends_nothing_constructed(
    server: Any, both: Path, tmp_path: Path
) -> None:
    scenario = _scenario(
        server,
        [
            {"share_text": ""},
            {"share_click": "share-show"},
            {"share_text": "!E2!" + "A" * 60_000},
            {"share_click": "share-show"},
        ],
        [],
    )
    out = _drive(tmp_path / "node", scenario)
    empty, long = out["steps"][1], out["steps"][3]
    assert _share_bodies(empty) == [] and _share_bodies(long) == []
    assert empty["share"]["status"] == "Paste a share string first."
    assert long["share"]["statusRole"] == "alert"
    assert "too long for the page" in long["share"]["status"]
