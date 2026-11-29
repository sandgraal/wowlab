"""simlink: "Open in WoWSims", the sim's share link from the record (M22-17).

WoWSims (wowsims/forever, MIT) opens a character from its own share link:
the spec page's address (`link_sites.toml`, `[sim]`) with the settings in
the `#` part, the `IndividualSimSettings` message in protobuf's binary
form, zlib-wrapped deflate, then standard base64 (`ui/sim/state/
sim_links.ts`, `encodeLinkHash`; `wowsimcli decodelink` reads the same).
This module writes that message from `char sim-export`'s export, so the
link carries what the pasted text carries, and `links.wowsims_sim` makes
the address. Nothing is fetched and nothing is sent: the browser opens the
address when the player clicks it, and the `#` part never reaches the
site's server; the sim's script reads it in the page.

The encoder is protobuf's wire format for the few fields written, and
nothing more: varints for the numbers (wire type 0), length-delimited
records (wire type 2) for the string and the messages, in field-number
order. The field numbers, the proto version stamped into both
`api_version` fields, the setting categories and each class's spec pages
are `[link]` of `wowsims_format.toml`, read from the commit it names.

What the link carries, from the export: the class (the sim's Class enum,
numbered by ChrClasses id, so the record's class id), the talent string,
and the gear, one ItemSpec per sim slot (item id, random suffix, enchant;
an empty slot an empty ItemSpec, as the sim writes it). The address's
`?i=gt` makes the page apply Gear and Talents only. The race is left out:
the page applies a link's race only with its Miscellaneous settings (the
spec's options, reaction time, distance from the target, professions),
which a link carrying only the race would reset. The level is left out: the
message has no level, and the sim models one. Both are listed
(`SimLink.left_out`).

The page is the class's spec page of the talent tree with the most points
(`[link.pages.<class>]`; a tie goes to the first such tree), or the class's
default page when the export has no talents or no points; `picked` says
which and why. Whether WoWSims opens the link as built is the owner's
check: the oracle is a link the sim itself made for the same character,
decoded field by field (tests/fixtures, once recorded). Nothing here names
a client folder, a product or a build (L6): the room of the address comes
from the client's version through `links`.
"""

from __future__ import annotations

import base64
import zlib
from collections.abc import Mapping, Sequence
from typing import Any

from pydantic import BaseModel, ConfigDict

from wowlab_core import links, simexport

__all__ = [
    "SimLink",
    "SimLinkError",
    "build",
    "encode_settings",
    "link_hash",
    "page_of",
]

_INT32_MAX = (1 << 31) - 1
_MAX_TALENTS = 256  # more than three trees of digits and two dashes
_TALENT_CHARS = frozenset("0123456789-")


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)


class SimLinkError(ValueError):
    """The export holds a value the link cannot carry; the message says
    which, in the player's words."""


class SimLink(_Model):
    """WoWSims' share link for a character, or why there is none (`url`
    None, `why` the reason). `page` is the sim's page (`warlock/dps`),
    `page_name` its name as the sim gives it, `picked` how it was chosen;
    `left_out` what the export carries that the link does not, and `note`
    the one paragraph the CLI, `--json` and the page show."""

    url: str | None
    why: str | None
    site: str
    site_name: str
    label: str
    page: str | None
    page_name: str | None
    picked: str | None
    left_out: list[simexport.LeftOut]
    note: str


# ─── protobuf's wire format, for the fields written ─────────────────────────

_VARINT = 0
_LENGTH = 2


def _varint(value: int) -> bytes:
    if value < 0:
        raise SimLinkError("a negative number has no place in the link")
    out = bytearray()
    while True:
        low = value & 0x7F
        value >>= 7
        if value:
            out.append(low | 0x80)
        else:
            out.append(low)
            return bytes(out)


def _key(field: int, wire: int) -> bytes:
    return _varint((field << 3) | wire)


def _int32(field: int, value: int, what: str) -> bytes:
    """An int32 field; proto3 writes nothing for 0."""
    if type(value) is not int or not 0 <= value <= _INT32_MAX:
        raise SimLinkError(f"{what} is not a number the sim's link takes")
    return b"" if value == 0 else _key(field, _VARINT) + _varint(value)


def _length(field: int, payload: bytes) -> bytes:
    return _key(field, _LENGTH) + _varint(len(payload)) + payload


def _item(item: object, fields: simexport.LinkFields, at: int) -> bytes:
    """One ItemSpec: an empty one for an empty slot."""
    if item is None:
        return b""
    if not isinstance(item, Mapping):
        raise SimLinkError(f"the item in sim slot {at} is not an item")
    unknown = set(item) - {"id", "enchant", "random_suffix"}
    if unknown:
        raise SimLinkError(f"the item in sim slot {at} holds {', '.join(sorted(unknown))}")
    what = f"the item in sim slot {at}"
    return b"".join(
        [
            _int32(fields.item_id, item.get("id", 0), what),
            _int32(fields.item_random_suffix, item.get("random_suffix", 0), what),
            _int32(fields.item_enchant, item.get("enchant", 0), what),
        ]
    )


def encode_settings(
    class_id: int,
    talents: str | None,
    items: Sequence[object] | None,
    fmt: simexport.SimFormat,
) -> bytes:
    """The `IndividualSimSettings` message holding a player of the sim's
    class `class_id` with the talent string `talents` and the export's
    `gear.items` (one per sim slot, `None` for an empty one; fewer than the
    sim's slots are filled with empty ones; `items` None leaves the gear
    out), and both `api_version` fields. Raises `SimLinkError` for a value
    the link cannot carry."""
    f = fmt.link.fields
    version = fmt.link.api_version
    # (field number, its bytes), written in field-number order.
    player: list[tuple[int, bytes]] = [
        (f.player_class, _int32(f.player_class, class_id, "the class")),
        (f.player_api_version, _int32(f.player_api_version, version, "the version")),
    ]
    if items is not None:
        slots = len(fmt.format.slots)
        if len(items) > slots:
            raise SimLinkError(f"the gear holds more than the sim's {slots} slots")
        padded = [*items, *([None] * (slots - len(items)))]
        specs = b"".join(
            _length(f.equipment_items, _item(item, f, at)) for at, item in enumerate(padded)
        )
        player.append((f.player_equipment, _length(f.player_equipment, specs)))
    if talents:
        if len(talents) > _MAX_TALENTS or not set(talents) <= _TALENT_CHARS:
            raise SimLinkError("the talent string is not one the sim's link takes")
        player.append((f.player_talents, _length(f.player_talents, talents.encode("ascii"))))
    body = b"".join(part for _, part in sorted(player, key=lambda pair: pair[0]))
    settings = [
        (f.settings_player, _length(f.settings_player, body)),
        (f.settings_api_version, _int32(f.settings_api_version, version, "the version")),
    ]
    return b"".join(part for _, part in sorted(settings, key=lambda pair: pair[0]))


def link_hash(data: bytes) -> str:
    """`data` as the sim's link carries it: zlib-wrapped deflate, then
    standard base64 with its padding."""
    return base64.b64encode(zlib.compress(data, 9)).decode("ascii")


# ─── the page ────────────────────────────────────────────────────────────────


def page_of(klass: str, talents: str | None, fmt: simexport.SimFormat) -> tuple[str, str, str]:
    """The sim's page for class `klass` (the spec's key), its name, and how
    it was picked, in the player's words: the page of the talent tree with
    the most points (the first of a tie), else the class's default page."""
    pages = fmt.link.pages[klass]
    points = [0] * len(pages.trees)
    for at, tree in enumerate((talents or "").split("-")[: len(points)]):
        points[at] = sum(int(d) for d in tree if d.isdigit())
    best = max(range(len(points)), key=lambda t: (points[t], -t))
    if points[best] > 0:
        spec = pages.trees[best]
        tree = pages.tree_names[best]
        picked = f"the page of the talent tree with the most points, {tree}"
        if pages.trees.count(spec) == len(pages.trees):
            picked = "the class's one page"
    else:
        spec = pages.default
        picked = "the class's first page, as the record has no talent points to choose by"
        if len(set(pages.trees)) == 1:
            picked = "the class's one page"
    name = klass.capitalize()
    spec_name = pages.names[spec]
    return spec, f"{name} {spec_name}" if spec_name else name, picked


# ─── the link ────────────────────────────────────────────────────────────────

_LEFT_RACE = (
    "the sim's link sets the race only together with the spec's options, reaction time and "
    "distance from the target, which it would reset; choose it on the sim's page"
)
_LEFT_LEVEL = "the sim's link has no place for it; the sim simulates a level {level} character"
_NOTE = (
    "Open in WoWSims opens the sim's {page} page ({picked}) with this character's gear and "
    "talents; they travel after the # of the address, which your browser does not send to "
    "the site. Whether WoWSims opens it as built is not yet confirmed."
)


def build(
    export: Mapping[str, Any],
    *,
    version: str | None,
    fmt: simexport.SimFormat | None = None,
    sites: links.LinkSites | None = None,
) -> SimLink:
    """The share link for `export` (`SimExport.export`, as `simexport.build`
    returns it), for a client of `version` (it picks the room). Never
    raises: an export the link cannot carry, or an address that does not
    check out, gives no link and why."""
    fmt = fmt if fmt is not None else simexport.load_format()
    klass = export.get("class")
    left_out: list[simexport.LeftOut] = []
    if "race" in export:
        left_out.append(simexport.LeftOut(what="race", why=_LEFT_RACE))
    if "level" in export:
        why = _LEFT_LEVEL.format(level=fmt.format.level)
        left_out.append(simexport.LeftOut(what="level", why=why))
    ids = {name: game for game, name in fmt.classes.items()}
    page = page_name = picked = None
    try:
        if not isinstance(klass, str) or klass not in ids:
            raise SimLinkError("the export names no class the sim has")
        talents = export.get("talents")
        if talents is not None and not isinstance(talents, str):
            raise SimLinkError("the talent string is not one the sim's link takes")
        gear = export.get("gear")
        items = gear.get("items") if isinstance(gear, Mapping) else None
        if gear is not None and not isinstance(items, list):
            raise SimLinkError("the gear is not a list of slots")
        data = encode_settings(ids[klass], talents, items, fmt)
        spec, page_name, picked = page_of(klass, talents, fmt)
        page = f"{klass}/{spec}"
        made = links.wowsims_sim(klass, spec, link_hash(data), version=version, sites=sites)
    except SimLinkError as exc:
        # No class, page or hash gives no link, with the site named; the
        # reason is what the export could not carry.
        refused = links.wowsims_sim(None, None, None, version=version, sites=sites)
        assert isinstance(refused, links.NoLink)
        made = refused.model_copy(update={"why": str(exc)})
    if isinstance(made, links.Link):
        note = _NOTE.format(page=page_name, picked=picked)
        return SimLink(
            url=made.url, why=None, site=made.site, site_name=made.site_name, label=made.label,
            page=page, page_name=page_name, picked=picked, left_out=left_out, note=note,
        )  # fmt: skip
    return SimLink(
        url=None, why=made.why, site=made.site, site_name=made.site_name, label=made.label,
        page=None, page_name=None, picked=None, left_out=left_out,
        note=f"No Open in WoWSims link: {made.why}.",
    )  # fmt: skip
