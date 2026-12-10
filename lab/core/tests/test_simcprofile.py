"""`simcprofile` (M25-36): one character as a SimulationCraft profile for simc-forever.

Golden-tested on the real lab-addon record of `macos-71139`
(Sandgraal-Rizzen, schema 5, an Undead warlock at level 30 with ten class
talents ranked and seventeen filled slots, one with a content tuning
modifier). The expected profile,
`snapshots/simc/macos-71139-Sandgraal-Rizzen.simc`, was checked by hand
against the record's item links and talent nodes; it is wowlab's reading
of the option names at the commit `simc_format.toml` pins, and no simc ran
it (owner decision of 2026-12-08: profile export only).

Tests labelled `constructed` change one value of the real record or a slot
(a hostile name, a class or race simc lacks, gems, another modifier, no
export string) or give hostile format files and profile text: ADR-0048
decision 4's cases (a newline, a leading `=`, a control character) among
them. Nothing reads or writes an install.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from wowlab_core import dressing, gear, itemlink, labaddon, simcprofile

FIXTURES = Path(__file__).resolve().parent / "fixtures"
SNAPSHOT = (
    Path(__file__).resolve().parent / "snapshots" / "simc" / "macos-71139-Sandgraal-Rizzen.simc"
)
RIZZEN = (
    FIXTURES
    / "macos-71139/forever/WTF/Account/LABACCOUNTA/1/Sandgraal-Rizzen/SavedVariables/WowLab.lua"
)
COMMIT = "f5b13466e5eb74e5bb03dc5022243898cda19b3c"
DATA_BUILD = "1.60.1.71309"
TALENTS = [
    (105913, 130643, 1), (105914, 130644, 2), (105916, 130646, 1), (105917, 130647, 2),
    (105919, 130649, 2), (105920, 130650, 2), (105923, 130653, 2), (105924, 130654, 5),
    (105925, 130655, 2), (110876, 137874, 2),
]  # fmt: skip


def _record() -> labaddon.CharDB:
    return labaddon.read_char(RIZZEN)


def _slots(record: labaddon.CharDB) -> list[gear.GearSlot]:
    assert isinstance(record.gear, labaddon.Gear)
    slots, _ = gear.rows(record.gear, gear.shipped_slot_table())
    return slots


def _name(record: labaddon.CharDB) -> str | None:
    name = getattr(record.identity, "name", None)
    return name if isinstance(name, str) else None


def _profile(
    record: labaddon.CharDB | None = None,
    *,
    name: str | None = "",
    slots: list[gear.GearSlot] | None = None,
    identity: labaddon.CharIdentity | None = None,
) -> simcprofile.SimcProfile:
    record = record if record is not None else _record()
    return simcprofile.build(
        identity if identity is not None else labaddon.identity_of(record),
        slots if slots is not None else _slots(record),
        name=_name(record) if name == "" else name,
        level=dressing.level_of(record),
        talents=simcprofile.talents_of(record),
        record_build=labaddon.client_build(record),
    )


def _whats(profile: simcprofile.SimcProfile) -> list[str]:
    return [f"{x.what}: {x.why}" for x in profile.left_out]


def _lines(profile: simcprofile.SimcProfile) -> list[str]:
    return profile.text.split("\n")


# ─── the shipped format ──────────────────────────────────────────────────────


def test_the_shipped_format_names_the_pinned_commits() -> None:
    fmt = simcprofile.load_format()
    assert fmt.source.repository == "https://github.com/simulationcraft/simc-forever"
    assert fmt.source.commit == COMMIT
    assert fmt.addon.repository == "https://github.com/simulationcraft/simc-addon"
    assert fmt.profile.spec == "unknown"
    assert fmt.modifiers.content_tuning == 28
    assert fmt.modifiers.drop_level == 9
    assert fmt.source.data_build == DATA_BUILD


def test_every_client_slot_has_a_simc_option() -> None:
    """The client's slots 1 to 19 (`gear_slots.toml`), each to the option
    the SimC addon writes for it."""
    fmt = simcprofile.load_format()
    names = gear.shipped_slot_table().slots
    assert set(fmt.slots) == set(names)
    assert fmt.slots[9] == "wrist" and fmt.slots[3] == "shoulder" and fmt.slots[18] == "ranged"


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (('"9" = "warlock"', '"9" = "war lock"'), "not a simc option word"),
        (('"5" = "undead"', '"5" = "undead\\nlevel=1"'), "not a simc option word"),
        (('"1" = "head"', '"1" = "=head"'), "not a simc option word"),
        (('"2" = "neck"', '"2" = "head"'), "two slots share a name"),
        (('spec = "unknown"', 'spec = "un known"'), "spec"),
        (('"9" = "warlock"', '"x" = "warlock"'), "is not an id"),
        (("content_tuning = 28", "content_tuning = 0"), "content_tuning"),
        (("drop_level = 9", "drop_level = 28"), "the same modifier type"),
        (('data_build = "1.60.1.71309"', 'data_build = "1.60.1"'), "data_build"),
        (('"9" = "warlock"', '"9" = "level"'), "share a name"),
    ],
    ids=lambda v: "constructed" if isinstance(v, tuple) else None,
)
def test_a_format_file_with_an_unsafe_name_is_refused_constructed(
    change: tuple[str, str], message: str
) -> None:
    text = (Path(simcprofile.__file__).parent / simcprofile.FORMAT_FILE).read_text(encoding="utf-8")
    old, new = change
    assert old in text
    with pytest.raises(simcprofile.FormatError, match=message):
        simcprofile.parse_format(text.replace(old, new, 1))


# ─── the golden profile ──────────────────────────────────────────────────────


def test_the_fixture_character_is_the_recorded_profile() -> None:
    profile = _profile()
    assert profile.text + "\n" == SNAPSHOT.read_text(encoding="utf-8")
    assert profile.name == "Sandgraal"
    assert profile.talents_from == "loadout_string"
    assert profile.record_build == "1.60.1.71139"
    assert profile.source_commit == COMMIT
    assert profile.data_build == DATA_BUILD
    assert profile.left_out == []
    simcprofile.check_profile(profile.text)


def test_a_record_of_another_build_says_so() -> None:
    """The capture was saved by 1.60.1.71139; simc-forever's data at the
    read commit is 1.60.1.71309."""
    note = _profile().note
    assert note.endswith(
        "This character was saved by game build 1.60.1.71139; simc-forever's data at the read "
        "commit is 1.60.1.71309; items or talents of another build or game version may not load."
    )


def test_a_record_of_the_data_build_says_nothing_more_constructed() -> None:
    record = _record()
    profile = simcprofile.build(
        labaddon.identity_of(record),
        _slots(record),
        name="Sandgraal",
        level=30,
        talents=simcprofile.talents_of(record),
        record_build=DATA_BUILD,
    )
    assert "saved by game build" not in profile.note and "names no game build" not in profile.note
    assert simcprofile.build_caveat(DATA_BUILD) is None
    assert "# WoW 1.60.1.71309" in _lines(profile)


@pytest.mark.parametrize("build", [None, "1.60.1", "x\nsave=y"], ids=repr)
def test_a_record_without_a_readable_build_says_so_constructed(build: str | None) -> None:
    caveat = simcprofile.build_caveat(build)
    assert caveat == (
        "The record names no game build wowlab can read; simc-forever's data at the read commit "
        "is 1.60.1.71309; items or talents of another build or game version may not load."
    )


def test_the_profile_carries_every_link_field_it_writes() -> None:
    """Each item line holds the link's item id, enchant, bonus ids and the
    content tuning modifier (28:5237 on the waist), as the raw link has them."""
    record = _record()
    lines = _lines(_profile(record))
    fmt = simcprofile.load_format()
    for s in _slots(record):
        link = itemlink.parse(s.raw_link)
        [line] = [x for x in lines if x.startswith(fmt.slots[s.slot] + "=")]
        assert f",id={link.item_id}" in line
        assert (f"enchant_id={link.enchant_id}" in line) is bool(link.enchant_id)
        if link.bonus_ids:
            assert "bonus_id=" + "/".join(str(b) for b in link.bonus_ids) in line
    assert "waist=,id=6908,content_tuning=5237" in lines


def test_the_talents_are_the_decoders_node_to_entry_ids() -> None:
    talents = simcprofile.talents_of(_record())
    assert talents.talents_from == "loadout_string" and talents.loadout_unused is None
    assert [(t.node, t.entry, t.rank) for t in talents.talents] == TALENTS
    assert talents.left_out == []


def test_the_record_nodes_say_the_same_talents_as_the_string() -> None:
    """The fallback reading (the record's own nodes) agrees with the
    decoder on the real record."""
    record = _record()
    section = record.talents.class_ if record.talents is not None else None
    assert isinstance(section, labaddon.ClassTalents)
    without = section.model_copy(update={"export": None})
    talents_section = record.talents
    assert talents_section is not None
    edited = record.model_copy(
        update={"talents": talents_section.model_copy(update={"class_": without})}
    )
    talents = simcprofile.talents_of(edited)
    assert talents.talents_from == "record"
    assert talents.loadout_unused == "the record holds no export string"
    assert [(t.node, t.entry, t.rank) for t in talents.talents] == TALENTS


def test_an_unreadable_export_string_falls_back_to_the_record_constructed() -> None:
    record = _record()
    section = record.talents.class_ if record.talents is not None else None
    assert isinstance(section, labaddon.ClassTalents)
    talents_section = record.talents
    assert talents_section is not None
    bad = section.model_copy(update={"export": "!!!!"})
    edited = record.model_copy(
        update={"talents": talents_section.model_copy(update={"class_": bad})}
    )
    talents = simcprofile.talents_of(edited)
    assert talents.talents_from == "record"
    assert talents.loadout_unused is not None
    assert talents.loadout_unused.startswith("the export string cannot be read")
    assert len(talents.talents) == len(TALENTS)


# ─── ADR-0048 decision 4: no string from the install adds an option ─────────


@pytest.mark.parametrize(
    "hostile",
    [
        "Sandgraal\nlevel=60",
        "Sandgraal\r\nsave=/tmp/x.simc",
        "\nhtml=out.html",
        "=output=x",
        "Sand\x00graal",
        "Sand\x1bgraal",
        "Sand\x7fgraal",
        "Sand\u2028json2=x.json",
        "Sand\u2029graal",
        "Sand\u202egraal",
        'Sand"graal',
        "Sand graal",
        "Sand=graal",
        "$(x)",
        "Sand1",
        "x" * 65,
    ],
    ids=lambda v: "constructed",
)
def test_a_hostile_name_is_left_out_and_adds_no_option_constructed(hostile: str) -> None:
    profile = _profile(name=hostile)
    lines = _lines(profile)
    assert profile.name == simcprofile.UNNAMED
    assert lines[2] == f'warlock="{simcprofile.UNNAMED}"'
    assert hostile not in profile.text
    assert _whats(profile)[0] == (
        "name: it holds a character other than a letter, which the profile does not carry"
    )
    # The same options as the golden profile, and no other.
    golden = SNAPSHOT.read_text(encoding="utf-8").rstrip("\n").split("\n")
    assert [x.split("=", 1)[0] for x in lines] == [x.split("=", 1)[0] for x in golden]
    simcprofile.check_profile(profile.text)


@pytest.mark.parametrize("name", ["Lilithßloodmoon", "Ønslaught", "Ab"], ids=lambda v: v)
def test_a_name_of_letters_is_written(name: str) -> None:
    """Names of other players in the committed captures hold letters other
    than ASCII (`Ønslaught`); a character's own name may too. Letters are
    written as they are."""
    profile = _profile(name=name)
    assert _lines(profile)[2] == f'warlock="{name}"'
    assert profile.left_out == []


def test_a_record_without_a_name_says_so_constructed() -> None:
    profile = _profile(name=None)
    assert profile.name == simcprofile.UNNAMED
    assert _whats(profile) == ["name: the record holds none"]


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ('warlock="A"\nlevel=30\x0blevel=60', "U\\+000B"),
        ('warlock="A"\rsave=x', "U\\+000D"),
        ('warlock="A"\u2028save=x', "U\\+2028"),
        ('warlock="A"\n=save=x', "starts with '='"),
        ('warlock="A"\n save=x', "not an option wowlab writes"),
        ('warlock="A"\nSave=x', "not an option wowlab writes"),
        ('warlock="A"\nsave=x.simc', "not an option wowlab writes"),
        ('warlock="A"\noutput=/tmp/x.txt', "not an option wowlab writes"),
        ('warlock="A"\ninput=/tmp/x.simc', "not an option wowlab writes"),
        ('warlock="A"\njson2=x.json', "not an option wowlab writes"),
        ('warlock="A"\nmade_up=1', "not an option wowlab writes"),
        ('warlock="A"\njust words', "not an option wowlab writes"),
        ('warlock="A"\nhead=,id=1$(x)', "a value wowlab does not write"),
        ('warlock="A"\nlevel=$(level)', "a value wowlab does not write"),
        ('warlock="A"\nlevel=30 save=x.simc', "a value wowlab does not write"),
        ('warlock="A"\nlevel=30\tsave=x', "U\\+0009"),
        ('warlock="A"\nrace=', "a value wowlab does not write"),
        ('warlock="A"\nrace="undead"', "a value wowlab does not write"),
        ("warlock=A", "a value wowlab does not write"),
        ('warlock="A B"', "a value wowlab does not write"),
        ('warlock="A1"', "a value wowlab does not write"),
        ('warlock="A" save=x', "a value wowlab does not write"),
    ],
    ids=lambda v: "constructed" if "=" in v else None,
)
def test_check_profile_refuses_a_line_that_could_add_an_option_constructed(
    text: str, message: str
) -> None:
    with pytest.raises(simcprofile.ProfileTextError, match=message):
        simcprofile.check_profile(text)


def test_check_profile_passes_what_wowlab_writes() -> None:
    simcprofile.check_profile(
        '# a comment, with = and "quotes" in it\n\nwarlock="Øns"\nlevel=30\nrace=undead\n'
        "spec=unknown\nclass_talents=1:2/3:4\nhead=,id=1,gem_id=7/0/12,bonus_id=2/3,"
        "drop_level=25,content_tuning=5237"
    )
    simcprofile.check_profile(SNAPSHOT.read_text(encoding="utf-8").rstrip("\n"))


# ─── what is left out ────────────────────────────────────────────────────────


def test_a_class_simc_lacks_is_refused_constructed() -> None:
    record = _record()
    identity = labaddon.identity_of(record).model_copy(update={"class_id": 6})
    with pytest.raises(simcprofile.SimcProfileError, match="class id 6"):
        _profile(record, identity=identity)


def test_a_race_simc_lacks_is_left_out_constructed() -> None:
    record = _record()
    identity = labaddon.identity_of(record).model_copy(update={"race_id": 999})
    profile = _profile(record, identity=identity)
    assert not any(x.startswith("race=") for x in _lines(profile))
    assert _whats(profile) == ["race: race id 999 is not one of simc's races"]


def test_gems_are_written_by_position_as_the_addon_does_constructed() -> None:
    """The capture's links hold no gems: one is given gems 7 and 12 in its
    first and third gem fields, written `gem_id=7/0/12` (the second field 0,
    the empty fourth trimmed), between `enchant_id` and `bonus_id`."""
    record = _record()
    slots = _slots(record)
    head = slots[0]
    assert "item:10289::::::::30:" in head.raw_link
    raw = head.raw_link.replace("item:10289::::::::30:", "item:10289::7::12::::30:")
    slots[0] = head.model_copy(update={"raw_link": raw, "gem_ids": [7, 12]})
    profile = _profile(record, slots=slots)
    assert "head=,id=10289,gem_id=7/0/12,bonus_id=12761" in _lines(profile)
    assert profile.left_out == []


def test_drop_level_and_content_tuning_are_written_in_link_order_constructed() -> None:
    """Modifier 9 is `drop_level=` and 28 `content_tuning=`, in the link's
    order; a second of either and any other type are listed; so is the
    link's suffix field."""
    record = _record()
    slots = _slots(record)
    head = slots[0]
    modifiers = [
        itemlink.LinkModifier(type=28, value=77, raw=("28", "77")),
        itemlink.LinkModifier(type=9, value=25, raw=("9", "25")),
        itemlink.LinkModifier(type=9, value=26, raw=("9", "26")),
        itemlink.LinkModifier(type=50, value=1, raw=("50", "1")),
    ]
    slots[0] = head.model_copy(
        update={"suffix_id": 3, "upgrade": head.upgrade.model_copy(update={"modifiers": modifiers})}
    )
    profile = _profile(record, slots=slots)
    assert "head=,id=10289,bonus_id=12761,content_tuning=77,drop_level=25" in _lines(profile)
    assert _whats(profile) == [
        "slot 1 Head: Durable Hat of Shadow Wrath: its link modifier 9:26: a second drop_level, "
        "not written",
        "slot 1 Head: Durable Hat of Shadow Wrath: its link modifier 50:1: not written",
        "slot 1 Head: Durable Hat of Shadow Wrath: its link's suffix field (3): a random "
        "suffix is its bonus id",
    ]


def test_a_slot_simc_lacks_is_listed_constructed() -> None:
    record = _record()
    slots = _slots(record)
    slots[0] = slots[0].model_copy(update={"slot": 0})
    profile = _profile(record, slots=slots)
    assert not any(x.startswith("head=") for x in _lines(profile))
    assert _whats(profile)[0].endswith("simc has no such slot")


def test_the_note_says_simc_is_built_by_the_player_and_some_models_are_early() -> None:
    note = _profile().note
    assert "you build it yourself" in note
    assert "some of its class models are early and simulate few spells or none" in note
    assert f"When its source was read (commit {COMMIT[:7]}), simc-forever published no " in note
    assert "[verify]" not in note
    # The classes are named in the docs only, never here.
    fmt = simcprofile.load_format()
    assert not any(name in note.lower() for name in fmt.classes.values())
