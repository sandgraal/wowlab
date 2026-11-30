"""Constructed combat-log lines for the world PvP tests (M20-18).
CONSTRUCTED INPUT, built at run time from the real fixture's line shapes.

The one real combat log in the repository
(`fixtures/macos/forever/Logs/WoWCombatLog-040126_021630.txt`, one solo
fight against one NPC) holds no other player. Every PvP line here is one of
that log's real lines with its NPC (GUID, quoted name, flags) or its owner
swapped for an invented player, and its timestamp replaced: the field
layout, the advanced block, the quoting and the CRLF are the real log's.
The flags of a hostile player (`0x548`: outsider, hostile, controlled by a
player, a player) and of a friendly one (`0x512`: party, friendly, player,
player) are the client's bit values by community documentation, not shown
by any fixture (not yet confirmed).

Keys are the four invented keys of the repository's fixed list; GUIDs are
invented (`Player-9998-…`, the scrubbed shape of another player's id).
"""

from __future__ import annotations

from pathlib import Path

FIXTURE = (
    Path(__file__).resolve().parents[1]
    / "fixtures"
    / "macos"
    / "forever"
    / "Logs"
    / "WoWCombatLog-040126_021630.txt"
)
REAL = FIXTURE.read_bytes().decode("utf-8").split("\r\n")

OWNER_GUID = "Player-9999-00000001"
OWNER_NAME = "Labchard-LabrealmbPartbPartcPartd-"
OWNER_FLAGS = "0x511"
NPC_GUID = "Creature-0-1-0-2-1554-0000000000"
NPC_NAME = "Vampiric Duskbat"
NPC_FLAGS = "0x10a48"

HOSTILE = "0x548"
FRIENDLY = "0x512"

# Invented players: (GUID, unit name as the log writes it).
FOE_A = ("Player-9998-0000000A", "Inventeda-Fakerealm-")
FOE_B = ("Player-9998-0000000B", "Inventedb-Fakerealm-")
ALLY_C = ("Player-9998-0000000C", "Inventedc-Otherfakerealm-")
FOE_D = ("Player-9998-0000000D", "Inventedd-Otherfakerealm-")


def _line(n: int) -> str:
    """The real log's line `n` (1-based), without its CRLF."""
    return REAL[n - 1]


HEADER = _line(1)
ZONE = _line(2)  # ZONE_CHANGE,0,"Tirisfal Glades",0
SPELL_DAMAGE_YOU_TO_NPC = _line(7)
SWING_NPC_TO_YOU = _line(16)
LANDED_NPC_ON_YOU = _line(17)  # the same swing again, as SWING_DAMAGE_LANDED
PARTY_KILL_YOU = _line(77)
UNIT_DIED_NPC = _line(79)


def stamp(seconds: int) -> str:
    """A timestamp in the real log's shape (`M/D/YYYY HH:MM:SS.mmm-4`),
    `seconds` after 4/1/2026 02:16:30 at UTC-4 (the fixture's first line),
    kept within one day."""
    total = 2 * 3600 + 16 * 60 + 30 + seconds
    hh, rest = divmod(total, 3600)
    mm, ss = divmod(rest, 60)
    return f"4/1/2026 {hh:02d}:{mm:02d}:{ss:02d}.000-4"


def _at(line: str, seconds: int) -> str:
    return stamp(seconds) + line[line.index("  ") :]


def _as_player(line: str, who: tuple[str, str], flags: str) -> str:
    guid, name = who
    return (
        line.replace(NPC_GUID, guid).replace(f'"{NPC_NAME}"', f'"{name}"').replace(NPC_FLAGS, flags)
    )


def _owner_as(line: str, who: tuple[str, str], flags: str) -> str:
    guid, name = who
    return (
        line.replace(OWNER_GUID, guid)
        .replace(f'"{OWNER_NAME}"', f'"{name}"')
        .replace(OWNER_FLAGS, flags)
    )


def zone(
    seconds: int, instance: int = 0, name: str = "Tirisfal Glades", difficulty: int = 0
) -> str:
    """The real `ZONE_CHANGE` line, its fields changed (a battleground's
    instance id and difficulty are invented)."""
    return f'{stamp(seconds)}  ZONE_CHANGE,{instance},"{name}",{difficulty}'


def you_hit(foe: tuple[str, str], seconds: int, flags: str = HOSTILE) -> str:
    """Your spell damages `foe` (the real SPELL_DAMAGE, NPC swapped)."""
    return _at(_as_player(SPELL_DAMAGE_YOU_TO_NPC, foe, flags), seconds)


_SWING_OVERKILL = 29  # the third field after a swing's 19-field advanced block


def _overkill(line: str, value: int | None) -> str:
    """`line` (a real swing) with its overkill field set: the real log writes
    0 on the killing swing and -1 on every other."""
    if value is None:
        return line
    head, rest = line.split(",", 1)
    fields = rest.split(",")
    assert fields[_SWING_OVERKILL] == "-1"
    fields[_SWING_OVERKILL] = str(value)
    return head + "," + ",".join(fields)


def hits_you(
    foe: tuple[str, str], seconds: int, flags: str = HOSTILE, overkill: int | None = None
) -> str:
    """`foe` swings at you (the real SWING_DAMAGE, NPC swapped); with
    `overkill`, the killing swing."""
    return _at(_overkill(_as_player(SWING_NPC_TO_YOU, foe, flags), overkill), seconds)


_BLOCK_HEALTH = 10  # the current health in a swing's advanced block (field 8 + 2)


def _health(line: str, value: int | None) -> str:
    """`line` (a real swing whose advanced block describes you) with the
    block's current health set: 0 on the beta's killing `LANDED` line."""
    if value is None:
        return line
    head, rest = line.split(",", 1)
    fields = rest.split(",")
    assert fields[8] == OWNER_GUID, "the block describes you"
    fields[_BLOCK_HEALTH] = str(value)
    return head + "," + ",".join(fields)


def landed_on_you(
    foe: tuple[str, str] | None,
    seconds: int,
    flags: str = HOSTILE,
    overkill: int | None = None,
    health: int | None = None,
) -> str:
    """`foe`'s swing on you written as `SWING_DAMAGE_LANDED` (the real line
    17, the second line of the beta's swing, NPC swapped; its advanced
    block describes you, and its amount is `hits_you`'s): alone, the shape
    the launch client writes a creature's swing on a player in (M22-15).
    `foe` None: the real NPC's, as it is. `health` 0: the killing swing (the
    beta's killing `LANDED` keeps overkill -1 and writes health 0)."""
    line = LANDED_NPC_ON_YOU if foe is None else _as_player(LANDED_NPC_ON_YOU, foe, flags)
    return _at(_health(_overkill(line, overkill), health), seconds)


def you_fall(seconds: int, health: int = 100) -> str:
    """You take falling damage: `ENVIRONMENTAL_DAMAGE` in the launch slice's
    shape (`macos-71037/.../WoWCombatLog-010926_073444.txt` line 38: the
    advanced block describing you, then `Falling` and the amount, overkill
    0 even on a fall that did not kill), its unit and block swapped for you;
    `health` 0: a fall that killed you."""
    block = [OWNER_GUID, "0000000000000000", str(health), "1702", "673", "2", "1270"]
    block += ["0", "0", "0", "0", "1325", "1325", "0", "1823.43", "-4512.20", "1454"]
    block += ["6.0573", "25"]
    fields = ["0000000000000000", "nil", "0x80000000", "0x80000000"]
    fields += [OWNER_GUID, f'"{OWNER_NAME}"', OWNER_FLAGS, "0x80000000", *block]
    fields += ["Falling", "102", "102", "0", "1", "0", "0", "0", "nil", "nil", "nil"]
    return f"{stamp(seconds)}  ENVIRONMENTAL_DAMAGE," + ",".join(fields)


def pet_kills(foe: tuple[str, str], seconds: int) -> str:
    """Your pet's killing blow on `foe`: the real PARTY_KILL, its source
    an invented pet of yours (flags mine, friendly, player control, pet)."""
    pet = "Pet-0-1-0-2-416-0100000001"
    line = PARTY_KILL_YOU.replace(
        f'{OWNER_GUID},"{OWNER_NAME}",{OWNER_FLAGS}', f'{pet},"Invented Imp",0x1111'
    )
    return _at(_as_player(line, foe, HOSTILE), seconds)


def arena_start(seconds: int, instance: int = 2999) -> str:
    """An `ARENA_MATCH_START` line, its fields invented (no fixture shows
    one: instance id, an unknown field, the kind, your team)."""
    return f"{stamp(seconds)}  ARENA_MATCH_START,{instance},0,Skirmish,1"


def arena_end(seconds: int) -> str:
    """An `ARENA_MATCH_END` line, its fields invented (the winning team,
    the length, two ratings)."""
    return f"{stamp(seconds)}  ARENA_MATCH_END,1,300,0,0"


def npc_hits_you(seconds: int, overkill: int | None = None) -> str:
    """The real NPC swing at you, as it is; with `overkill`, the killing one."""
    return _at(_overkill(SWING_NPC_TO_YOU, overkill), seconds)


ENEMY_PET = "Pet-0-1-0-2-417-0200000002"


def enemy_pet_hits_you(owner: str, seconds: int, kind: str = "0x1148") -> str:
    """A hostile pet (flags outsider, hostile, controlled by a player, pet;
    `0x2148` a guardian) swings at you: the real swing, the NPC swapped for
    the pet, its advanced block naming `owner` as the pet's owner."""
    fields = SWING_NPC_TO_YOU.split(",", 1)[1].split(",")
    fields[0:4] = [ENEMY_PET, '"Invented Hound"', kind, "0x80000000"]
    fields[8:10] = [ENEMY_PET, owner]
    return f"{stamp(seconds)}  SWING_DAMAGE," + ",".join(fields)


def pet_spell(foe: tuple[str, str], seconds: int) -> str:
    """Your pet's spell on `foe`: the real SPELL_DAMAGE, source your pet
    (flags mine and pet), target the foe; on a spell line the advanced
    block describes the target, so it does not name the pet's owner."""
    pet = "Pet-0-1-0-2-416-0100000001"
    line = SPELL_DAMAGE_YOU_TO_NPC.replace(
        f'{OWNER_GUID},"{OWNER_NAME}",{OWNER_FLAGS}', f'{pet},"Invented Imp",0x1111'
    )
    return _at(_as_player(line, foe, HOSTILE), seconds)


def ally_hits(ally: tuple[str, str], foe: tuple[str, str], seconds: int) -> str:
    """`ally` damages `foe` (the real SPELL_DAMAGE, owner and NPC swapped)."""
    line = _owner_as(SPELL_DAMAGE_YOU_TO_NPC, ally, FRIENDLY)
    return _at(_as_player(line, foe, HOSTILE), seconds)


def pet_hits(foe: tuple[str, str], seconds: int, pet_flags: str = "0x1111") -> str:
    """Your pet swings at `foe`: the real SWING_DAMAGE with the NPC as the
    target, an invented pet as the source (flags mine, friendly, player
    control, pet; its advanced block names you as its owner)."""
    pet = "Pet-0-1-0-2-416-0100000001"
    fields = SWING_NPC_TO_YOU.split(",", 1)[1].split(",")
    # source: the pet; destination: the foe; advanced: the pet, owned by you.
    fields[0:4] = [pet, '"Invented Imp"', pet_flags, "0x80000000"]
    fields[4:8] = [foe[0], f'"{foe[1]}"', HOSTILE, "0x80000000"]
    fields[8:10] = [pet, OWNER_GUID]
    return f"{stamp(seconds)}  SWING_DAMAGE," + ",".join(fields)


def you_kill(foe: tuple[str, str], seconds: int) -> str:
    return _at(_as_player(PARTY_KILL_YOU, foe, HOSTILE), seconds)


def you_die(seconds: int) -> str:
    """The real UNIT_DIED with you as the unit that died."""
    line = UNIT_DIED_NPC.replace(NPC_GUID, OWNER_GUID).replace(f'"{NPC_NAME}"', f'"{OWNER_NAME}"')
    return _at(line.replace(NPC_FLAGS, OWNER_FLAGS), seconds)


def log(*lines: str) -> bytes:
    """A log: the real header and zone lines, then `lines`, CRLF each."""
    return ("\r\n".join([HEADER, ZONE, *lines]) + "\r\n").encode("utf-8")
