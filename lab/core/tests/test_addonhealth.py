"""`addonhealth`: the static scan of installed addons (M25-22).

Each flag is graded on a labelled constructed addon folder (every test id
here that builds one says `constructed`): the code an addon ships is
third-party text, and no real addon's Lua is a fixture in this repository.
The run over real files uses what the repository has: the captured TOCs of
`fixtures/macos-70888/` (rows in `fixtures/README.md`; their Lua files were
never captured, so every file line is a missing file) and the lab-addon's
own folder, `lab/addon/WowLab/`, as written. Every tree is built in
`tmp_path`; nothing reads or writes a real install.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest

from wowlab_core import addonhealth, layout
from wowlab_core.addonhealth import HealthFlag

FIXTURES = Path(__file__).resolve().parent / "fixtures"
CAPTURE = FIXTURES / "macos-70888"
LAB_ADDON = Path(__file__).resolve().parents[2] / "addon" / "WowLab"
FLAVOR = "_forever_"  # the capture's flavor folder; tests may name it (L6)
DOCS = {"C_Foo": frozenset({"Bar", "Baz"}), "string": frozenset({"join"})}


def _install(tmp_path: Path, addons: dict[str, dict[str, bytes]]) -> layout.Layout:
    root = tmp_path / "World of Warcraft"
    (root / FLAVOR).mkdir(parents=True)
    shutil.copy2(CAPTURE / ".build.info", root / ".build.info")
    shutil.copy2(CAPTURE / "forever" / ".flavor.info", root / FLAVOR / ".flavor.info")
    base = root / FLAVOR / "Interface" / "AddOns"
    base.mkdir(parents=True)
    for name, files in addons.items():
        for rel, data in files.items():
            path = base / name / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
    return layout.Layout(root / FLAVOR)


def _scan(
    tmp_path: Path,
    files: dict[str, bytes],
    *,
    name: str = "Labaddon",
    docs: dict[str, frozenset[str]] | None = None,
) -> addonhealth.AddonHealth:
    files = {f"{name}.toc": b"## Interface: 11500\n", **files}
    lay = _install(tmp_path, {name: files})
    (addon,) = lay.addons()
    return addonhealth.scan_addon(lay, addon, docs)


def _of(health: addonhealth.AddonHealth, kind: str) -> list[HealthFlag]:
    return [f for f in health.flags if f.kind == kind]


def _lua(*lines: str) -> bytes:
    return ("\n".join(lines) + "\n").encode()


# ─── runs_text_as_code ───────────────────────────────────────────────────────


def test_loadstring_and_runscript_are_flagged_with_their_lines_constructed(
    tmp_path: Path,
) -> None:
    code = _lua(
        "local f = loadstring('return 1')",  # 1
        "RunScript('print(1)')",  # 2
        "local g = load",  # 3: taken as a value
        "-- loadstring('in a comment')",  # 4
        "local s = 'loadstring(\"in a string\")'",  # 5
    )
    flags = _of(_scan(tmp_path, {"Core.lua": code}), "runs_text_as_code")
    assert [(f.file, f.line) for f in flags] == [("Core.lua", 1), ("Core.lua", 2), ("Core.lua", 3)]
    assert flags[0].detail == "calls loadstring, which runs text as code"
    assert flags[2].detail == "uses load, which runs text as code"


def test_a_local_field_or_method_named_load_is_not_flagged_constructed(tmp_path: Path) -> None:
    code = _lua(
        "local function load() return 1 end",
        "load()",
        "local t = { load = 1, loadstring = 2 }",
        "t.load()",
        "t:loadstring()",
        "function t.load() end",
        "function t:RunScript() end",
        "loadfile('x.lua')",  # not provided by the client [verify]: not flagged
        "dofile('x.lua')",
    )
    assert _of(_scan(tmp_path, {"Core.lua": code}), "runs_text_as_code") == []


def test_a_local_kept_under_the_globals_name_is_still_the_global_constructed(
    tmp_path: Path,
) -> None:
    code = _lua("local loadstring = loadstring", "loadstring('x')")
    flags = _of(_scan(tmp_path, {"Core.lua": code}), "runs_text_as_code")
    assert [f.line for f in flags] == [1, 2]


# ─── long_line, escaped_text, encoded_blob ───────────────────────────────────


def test_a_line_over_the_limit_is_flagged_and_one_at_it_is_not_constructed(
    tmp_path: Path,
) -> None:
    at = "x = " + "1" * (addonhealth.LONG_LINE - 4)
    over = "y = " + "1" * (addonhealth.LONG_LINE - 3)
    flags = _of(_scan(tmp_path, {"Core.lua": _lua(at, over)}), "long_line")
    assert [(f.line, f.detail) for f in flags] == [
        (2, f"a line of {addonhealth.LONG_LINE + 1} bytes")
    ]


def test_printable_escapes_are_flagged_and_escaped_separators_are_not_constructed(
    tmp_path: Path,
) -> None:
    hidden = "".join(f"\\{b}" for b in b"print('hidden text here, 32+ chars')")
    packed = "\\031\\030" * 40
    hex_like = "\\x68" * 40  # Lua 5.1 has no \x escape: not counted
    code = _lua(f'local a = "{hidden}"', f'local b = "{packed}"', f'local c = "{hex_like}"')
    flags = _of(_scan(tmp_path, {"Core.lua": code}), "escaped_text")
    assert [f.line for f in flags] == [1]
    assert flags[0].detail.startswith("a string of 36 numeric escapes")


def test_a_string_char_call_of_many_numbers_is_flagged_constructed(tmp_path: Path) -> None:
    numbers = ", ".join(str(65 + i % 26) for i in range(addonhealth.ESCAPED_MIN))
    few = ", ".join(["65"] * (addonhealth.ESCAPED_MIN - 1))
    code = _lua(f"local a = string.char({numbers})", f"local b = string.char({few})")
    flags = _of(_scan(tmp_path, {"Core.lua": code}), "escaped_text")
    assert [(f.line, f.detail) for f in flags] == [
        (1, f"a string.char call of {addonhealth.ESCAPED_MIN} numbers")
    ]


def test_a_long_packed_string_is_flagged_and_prose_is_not_constructed(tmp_path: Path) -> None:
    blob = ("QUJDRGVmZ2hpams0NTY3" * 60)[: addonhealth.BLOB_MIN]
    short = blob[:-1]
    prose = "the quick brown fox 123 " * 60
    code = _lua(
        f'local a = "{blob}"',
        f'local b = "{short}"',
        f'local c = "{prose}"',
        f"local d = [[\n{blob[:600]}\n{blob[600:]}]]",  # a long string over lines: still packed
    )
    flags = _of(_scan(tmp_path, {"Core.lua": code}), "encoded_blob")
    assert [f.line for f in flags] == [1, 4]


# ─── send_from_timer ─────────────────────────────────────────────────────────


def test_sends_inside_timers_and_onupdate_scripts_are_flagged_constructed(
    tmp_path: Path,
) -> None:
    code = _lua(
        "C_Timer.NewTicker(5, function()",  # 1
        "  C_ChatInfo.SendAddonMessage('P', 'm', 'GUILD')",  # 2
        "end)",
        "frame:SetScript('OnUpdate', function(self, elapsed)",  # 4
        "  SendChatMessage('hi', 'SAY')",  # 5
        "end)",
        "self:ScheduleRepeatingTimer(function()",  # 7
        "  local function inner() self:SendCommMessage('P', 'm', 'GUILD') end",  # 8
        "  inner()",
        "end, 1)",
        "SendChatMessage('not timed', 'SAY')",  # 11
        "C_Timer.After(1, SendStuff)",  # 12: by name, not followed
        "frame:SetScript('OnEvent', function() SendChatMessage('event', 'SAY') end)",  # 13
        "C_Timer.After(1, function() SendChatMessage('once', 'SAY') end)",  # 14
        "self:ScheduleTimer(function() self:SendCommMessage('P', 'm', 'GUILD') end, 5)",  # 15
    )
    flags = _of(_scan(tmp_path, {"Core.lua": code}), "send_from_timer")
    assert [(f.line, f.detail) for f in flags] == [
        (2, "calls SendAddonMessage from a repeating timer"),
        (
            5,
            "calls SendChatMessage from an OnUpdate script, which runs every frame while its "
            "frame is shown",
        ),
        (8, "calls SendCommMessage from a repeating timer"),
        (14, "calls SendChatMessage from a one-shot timer"),
        (15, "calls SendCommMessage from a one-shot timer"),
    ]


# ─── onupdate_every_frame ────────────────────────────────────────────────────


def test_an_onupdate_with_a_loop_and_no_clock_is_flagged_constructed(tmp_path: Path) -> None:
    code = _lua(
        "f:SetScript('OnUpdate', function(self, elapsed)",  # 1: flagged
        "  for i = 1, 100 do self:Update(i) end",
        "end)",
        "f:SetScript('OnUpdate', function(self, elapsed)",  # 4: throttled on elapsed
        "  self.t = (self.t or 0) + elapsed",
        "  if self.t < 0.1 then return end",
        "  for i = 1, 100 do self:Update(i) end",
        "end)",
        "f:HookScript('OnUpdate', function()",  # 9: throttled on a clock
        "  if GetTime() < nextRun then return end",
        "  while true do break end",
        "end)",
        "f:SetScript('OnUpdate', function(self) self:Show() end)",  # 13: light
        "f:HookScript('OnUpdate', function(self) CreateFrame('Frame') end)",  # 14: flagged
        "f:SetScript('OnShow', function() for i = 1, 9 do end end)",  # 15: not OnUpdate
    )
    flags = _of(_scan(tmp_path, {"Core.lua": code}), "onupdate_every_frame")
    assert [f.line for f in flags] == [1, 14]
    assert "a loop" in flags[0].detail and "calls CreateFrame" in flags[1].detail


# ─── sets_global ─────────────────────────────────────────────────────────────


def test_globals_set_are_flagged_once_and_locals_and_fields_are_not_constructed(
    tmp_path: Path,
) -> None:
    toc = (
        b"## Interface: 11500\n## SavedVariables: LabaddonSaved, OtherDB\n"
        b"## SavedVariablesMachine: MachineDB\n"
        b"## AddonCompartmentFunc: Compartment_OnClick\n"
        b"## AddonCompartmentFuncOnEnter: Compartment_OnEnter\n"
        b"Core.lua\n"
    )
    code = _lua(
        "count = 0",  # 1: flagged
        "count = count + 1",  # 2: same name, not again
        "local x",
        "x = 1",
        "local t = { a = 1, b = { c = 2 } }",
        "t.a = 2",
        "t[x] = 3",
        "function Helper() end",  # 8: flagged
        "local function Inner() end",
        "Inner = nil",  # 10: Inner is a local here
        "OtherDB = {}",  # 11: declared saved variables
        "SLASH_LABADDON1 = '/lab'",  # 12: a slash command
        "LabaddonFrame = CreateFrame('Frame')",  # 13: holds the addon's name
        "a, b = 1, 2",  # 14: both flagged
        "for i = 1, 3 do i = i + 1 end",
        "local function f(p) p = 1 end",
        "if x == 1 then y = 2 end",  # 17: flagged
        "f(function() z = 3 end)",  # 18: flagged, inside a function argument
        "local q = { r = function() w = 4 end }",  # 19: flagged
        "MachineDB = {}",  # SavedVariablesMachine
        "function Compartment_OnClick() end",  # named by AddonCompartmentFunc
        "Compartment_OnEnter = function() end",
    )
    flags = _of(_scan(tmp_path, {"Labaddon.toc": toc, "Core.lua": code}), "sets_global")
    assert [(f.line, f.detail) for f in flags] == [
        (1, "sets the global count"),
        (8, "sets the global Helper"),
        (14, "sets the global a"),
        (14, "sets the global b"),
        (17, "sets the global y"),
        (18, "sets the global z"),
        (19, "sets the global w"),
    ]


# ─── toc_file_missing ────────────────────────────────────────────────────────


def test_a_toc_file_line_with_no_file_is_flagged_constructed(tmp_path: Path) -> None:
    toc = (
        b"## Interface: 11500\r\n"
        b"Core.lua\r\n"
        b"Missing.lua\r\n"
        b"Libs\\LIB.lua\r\n"  # present as libs/lib.lua: the client compares without case
        b"Locales\\[TextLocale].lua\r\n"  # a variable: not checked
        b"..\\Other\\x.lua\r\n"  # outside the folder: not checked
        b"Core.lua [AllowLoadGameType standard]\r\n"
    )
    health = _scan(
        tmp_path,
        {"Labaddon.toc": toc, "Core.lua": b"", "libs/lib.lua": b""},
    )
    flags = _of(health, "toc_file_missing")
    assert [(f.file, f.line, f.detail) for f in flags] == [
        ("Labaddon.toc", 3, "names Missing.lua, which is not in the folder")
    ]


def test_a_missing_file_names_the_tocs_game_type_and_the_lines_condition_constructed(
    tmp_path: Path,
) -> None:
    toc = b"Gone.lua\nCore.lua\nLater.lua [AllowLoadGameType standard]\n"
    health = _scan(tmp_path, {"Labaddon_Mainline.toc": toc, "Core.lua": b""})
    flags = _of(health, "toc_file_missing")
    assert [(f.file, f.line, f.detail) for f in flags] == [
        (
            "Labaddon_Mainline.toc",
            1,
            "names Gone.lua, which is not in the folder (this TOC is for the game type Mainline)",
        ),
        (
            "Labaddon_Mainline.toc",
            3,
            "names Later.lua, which is not in the folder (this TOC is for the game type "
            "Mainline) (a line loaded only when [AllowLoadGameType standard])",
        ),
    ]


def test_a_suffix_that_is_no_game_type_is_named_as_a_suffix_constructed(
    tmp_path: Path,
) -> None:
    health = _scan(tmp_path, {"Labaddon_Options.toc": b"Gone.lua\n"})
    assert [f.detail for f in _of(health, "toc_file_missing")] == [
        "names Gone.lua, which is not in the folder (TOC suffix Options)"
    ]


def test_a_toc_not_named_after_the_folder_is_not_checked_constructed(tmp_path: Path) -> None:
    health = _scan(tmp_path, {"Other.toc": b"Missing.lua\n"})
    assert _of(health, "toc_file_missing") == []


# ─── api_not_documented ──────────────────────────────────────────────────────


def test_calls_the_documentation_does_not_list_are_flagged_constructed(tmp_path: Path) -> None:
    core = _lua(
        "C_Foo.Bar()",  # documented
        "C_Foo.Gone(1)",  # 2: flagged
        "C_Foo.Gone(2)",  # the same call again: one flag
        "C_Other.Thing()",  # a namespace the documentation does not have
        "if C_Foo.Maybe then C_Foo.Maybe() end",  # tested for first
        "C_Foo.Polyfilled()",  # assigned in another file of this addon
        "string.split(',', 'a,b')",  # Lua's own library
        "x.C_Foo.Gone()",  # a field of a table, not the namespace
        "C_Foo.Str 'x'",  # 9: a call with a string
    )
    compat = _lua("C_Foo.Polyfilled = function() end")
    health = _scan(tmp_path, {"Core.lua": core, "Compat.lua": compat}, docs=DOCS)
    flags = _of(health, "api_not_documented")
    assert sorted((f.file, f.line) for f in flags) == [("Core.lua", 2), ("Core.lua", 9)]
    assert any(
        f.detail
        == "calls C_Foo.Gone, which this game version's API documentation does not list under C_Foo"
        for f in flags
    )


def test_without_the_documentation_no_call_is_judged_constructed(tmp_path: Path) -> None:
    health = _scan(tmp_path, {"Core.lua": _lua("C_Foo.Gone()")}, docs=None)
    assert _of(health, "api_not_documented") == []


def test_a_function_defined_into_a_namespace_is_not_flagged_constructed(tmp_path: Path) -> None:
    code = _lua("function C_Foo.Mine() end", "C_Foo.Mine()")
    assert _of(_scan(tmp_path, {"Core.lua": code}, docs=DOCS), "api_not_documented") == []


# ─── the report ──────────────────────────────────────────────────────────────


def test_counts_hold_every_flag_and_the_list_is_capped_per_kind_constructed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(addonhealth, "MAX_SHOWN", 2)
    code = _lua(*(f"g{i} = {i}" for i in range(5)))
    health = _scan(tmp_path, {"Core.lua": code})
    assert health.counts == {"sets_global": 5}
    assert [f.line for f in health.flags] == [1, 2]
    assert health.files_scanned == 1 and health.bytes_scanned == len(code)


def test_only_lua_files_are_read_and_large_ones_are_named_constructed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(addonhealth, "MAX_LUA_BYTES", 10)
    health = _scan(
        tmp_path,
        {"Small.lua": b"x = 1", "Big.lua": b"y = 1 -- more than ten bytes", "UI.xml": b"<Ui/>"},
    )
    assert health.files_scanned == 1
    assert [(n.file, n.reason) for n in health.not_scanned] == [
        ("Big.lua", "larger than 10 bytes; not read")
    ]


@pytest.mark.skipif(os.name == "nt", reason="a symlink needs a privilege on Windows")
def test_a_link_inside_an_addon_is_named_and_not_followed_constructed(tmp_path: Path) -> None:
    outside = tmp_path / "outside.lua"
    outside.write_bytes(b"leak = 1\n")
    lay = _install(tmp_path, {"Labaddon": {"Labaddon.toc": b"Core.lua\n", "Core.lua": b""}})
    (lay.flavor_path / "Interface/AddOns/Labaddon/Linked.lua").symlink_to(outside)
    (addon,) = lay.addons()
    health = addonhealth.scan_addon(lay, addon)
    assert health.walk_incomplete
    assert [n.reason for n in health.not_scanned] == ["a link; not followed"]
    assert _of(health, "sets_global") == []


@pytest.mark.parametrize(
    "data",
    [
        b'x = "unterminated\nloadstring("y")\n',
        b"--[[ never closed\nloadstring('x')",
        b"x = [==[ never closed ]=] ]]",
        b"\x00\xff\xfe" * 300,
        b"end end end until ) } ]",
        b"function",
        b"local",
        b"for",
        b"f:SetScript('OnUpdate', function(",
    ],
    ids=["quote", "comment", "long", "binary", "closers", "fn", "local", "for", "header"],
)
def test_hostile_text_never_crashes_constructed(data: bytes) -> None:
    facts = addonhealth.scan_lua(data, "x.lua")
    assert all(f.file == "x.lua" for f in facts.flags)


def test_a_line_number_counts_crlf_and_cr_only_files_constructed() -> None:
    crlf = addonhealth.scan_lua(b"a_ok = 1\r\n\r\nloadstring('x')\r\n", "x.lua")
    cr = addonhealth.scan_lua(b"\r\rloadstring('x')", "x.lua")
    assert [f.line for f in crlf.flags if f.kind == "runs_text_as_code"] == [3]
    assert [f.line for f in cr.flags if f.kind == "runs_text_as_code"] == [3]


# ─── real files ──────────────────────────────────────────────────────────────


def test_the_captured_addons_and_the_lab_addon_scan_without_a_crash(tmp_path: Path) -> None:
    """The captured install's four addons (TOCs only: every Lua file they
    name was left out of the capture, so each file line is a missing file)
    and the lab-addon as it is in this repository."""
    root = tmp_path / "World of Warcraft"
    root.mkdir()
    shutil.copy2(CAPTURE / ".build.info", root / ".build.info")
    shutil.copytree(CAPTURE / "forever", root / FLAVOR)
    shutil.copytree(LAB_ADDON, root / FLAVOR / "Interface/AddOns/WowLab")
    lay = layout.Layout(root / FLAVOR)
    addons = lay.addons()
    assert {a.name for a in addons} >= {"Auctionator", "Baganator", "BanterBlocker", "WowLab"}
    api = addonhealth.ApiCheck(
        state="not_read",
        version=None,
        namespaces=0,
        functions=0,
        files=0,
        unread_files=0,
        reason="none",
    )
    scan = addonhealth.scan_addons(lay, addons, DOCS, api)
    by_name = {a.name: a for a in scan.addons}
    for name in ("Auctionator", "Baganator", "BanterBlocker"):
        a = by_name[name]
        toc_lines = sum(
            1
            for t in next(x for x in addons if x.name == name).tocs
            if t.matches_folder and t.document is not None
            for line in t.document.files
            if not line.variables
        )
        assert a.files_scanned == 0
        assert a.counts.get("toc_file_missing", 0) == toc_lines > 0
    lab = by_name["WowLab"]
    assert lab.files_scanned == len(list(LAB_ADDON.glob("*.lua"))) > 0
    assert "toc_file_missing" not in lab.counts
    assert "runs_text_as_code" not in lab.counts
    assert lab.not_scanned == [] and not lab.walk_incomplete
    # The report round-trips through its JSON form.
    assert addonhealth.AddonsHealth.model_validate_json(scan.model_dump_json()) == scan
