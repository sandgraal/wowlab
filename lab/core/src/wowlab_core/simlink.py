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
numbered by ChrClasses id, so the record's class id), the talent string
when the export has one, and the gear when it has a gear section, one
ItemSpec per sim slot (item id, random suffix, enchant; an empty slot an
empty ItemSpec, as the sim writes it). The address's `?i=` names exactly
the categories the message carries, `g` Gear and `t` Talents: the page
applies the categories `?i=` names and clears an applied one the message
does not carry (`Player.fromProto` sets the talent string, or new empty
gear, whatever the message holds), so a category the export lacks is not
named, the page keeps its own, and it is listed. An export with neither
gets no link. Applying Gear also resets the page's bonus stats and turns
its item swap off, and the page saves what it applied over that spec
page's saved settings; an item or enchant the sim does not know is left
empty there without a warning, where the pasted text's import names it.
The note says all of this.

The race is left out: a link can set it only by also resetting the spec's
options, reaction time and distance from the target (the Miscellaneous
category). The level is left out: the message has no level, and the sim
models one. Both are listed (`SimLink.left_out`).

The page is the class's spec page of the talent tree with the most points
(`[link.pages.<class>]`; a tie goes to the first such tree), or the class's
default page when the export has no talents or no points; `picked` says
which, why, and names the class's other pages. Whether WoWSims opens the
link as built is the owner's check: the oracle is a link the sim itself
made for the same character, decoded field by field (tests/fixtures, once
recorded). Nothing here names a client folder, a product or a build (L6):
the room of the address comes from the client's version through `links`.
"""

from __future__ import annotations

import base64
import re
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
# A talent string as the sim writes one: at most three trees of rank
# digits, joined with `-` (the empty string is no points).
_TALENTS = re.compile(r"[0-9]{0,64}(?:-[0-9]{0,64}){0,2}")
# The setting category each part of the message is applied under
# (`ui/sim/constants/sim_settings.ts`, `SIM_CATEGORY_KEYS`).
_GEAR, _TALENT = "g", "t"


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)


class SimLinkError(ValueError):
    """The export holds a value the link cannot carry; the message says
    which, in the player's words."""


class SimLink(_Model):
    """WoWSims' share link for a character, or why there is none (`url`
    None, `why` the reason). `carries` is what the link sets on the sim's
    page (`gear`, `talents`); `page` is the sim's page (`warlock/dps`),
    `page_name` its name as the sim gives it, `picked` how it was chosen
    and the class's other pages; `left_out` what the export holds, or lacks,
    that the link does not set, and `note` the one paragraph the CLI,
    `--json` and the page show."""

    url: str | None
    why: str | None
    site: str
    site_name: str
    label: str
    carries: list[str]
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
    class `class_id` with the talent string `talents` (None or "" writes
    none: proto3 leaves an empty string out) and the export's `gear.items`
    (one per sim slot, `None` for an empty one; fewer than the sim's slots
    are filled with empty ones; `items` None leaves the gear out), and both
    `api_version` fields. Raises `SimLinkError` for a value the link cannot
    carry."""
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
    if talents is not None:
        if not isinstance(talents, str) or not _TALENTS.fullmatch(talents):
            raise SimLinkError("the talent string is not one the sim's link takes")
        if talents:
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
    it was picked, in the player's words, naming the class's other pages:
    the page of the talent tree with the most points (the first of a tie),
    else the class's default page."""
    pages = fmt.link.pages[klass]
    points = [0] * len(pages.trees)
    for at, tree in enumerate((talents or "").split("-")[: len(points)]):
        points[at] = sum(int(d) for d in tree if d.isdigit())
    best = max(range(len(points)), key=lambda t: (points[t], -t))
    if len(pages.names) == 1:
        spec = pages.trees[best] if points[best] > 0 else pages.default
        picked = "the class's one page"
    else:
        if points[best] > 0:
            spec = pages.trees[best]
            picked = f"the page of the talent tree with the most points, {pages.tree_names[best]}"
        else:
            spec = pages.default
            picked = (
                "the export has no talent string to choose a page by"
                if talents is None
                else "the record has no talent points to choose a page by"
            )
        others = [name for page, name in pages.names.items() if page != spec]
        picked += f"; the class's other pages are {', '.join(others)}"
    name = klass.capitalize()
    spec_name = pages.names[spec]
    return spec, f"{name} {spec_name}" if spec_name else name, picked


# ─── the link ────────────────────────────────────────────────────────────────

_LEFT_RACE = (
    "a link can set the race only by also resetting the spec's options, reaction time and "
    "distance from the target, so it is left out; the pasted text carries it, or choose it "
    "on the sim's page"
)
_LEFT_LEVEL = "the sim's link has no place for it; the sim simulates a level {level} character"
_LEFT_PART = "{why}; the sim's page keeps its own"
_NOTE = (
    "Open in WoWSims opens the sim's {page} page ({picked}) with this character's {carried}, "
    "after the # of the address, which your browser does not send to the site. Opening it "
    "replaces the page's {replaced}, and the page saves that over its own saved settings for "
    "that page.{unknown} Whether WoWSims opens it as built is not yet confirmed."
)
_NOTE_GEAR = ", resets its bonus stats and turns its item swap off"
_NOTE_UNKNOWN = (
    " An item or enchant WoWSims does not know is left empty there without a warning; the "
    "pasted text's import names it."
)


def _reason(left_out: Sequence[simexport.LeftOut], what: str) -> str:
    for item in left_out:
        if item.what == what:
            return item.why
    return "not in the export"


def build(
    export: Mapping[str, Any],
    *,
    version: str | None,
    left_out: Sequence[simexport.LeftOut] = (),
    fmt: simexport.SimFormat | None = None,
    sites: links.LinkSites | None = None,
) -> SimLink:
    """The share link for `export` (`SimExport.export`, as `simexport.build`
    returns it, with its `left_out`, whose reasons are given for the
    talents or gear the export lacks), for a client of `version` (it picks
    the room). Never raises: an export the link cannot carry, one with
    neither gear nor talents, or an address that does not check out, gives
    no link and why."""
    fmt = fmt if fmt is not None else simexport.load_format()
    klass = export.get("class")
    talents = export.get("talents")
    gear = export.get("gear")
    out: list[simexport.LeftOut] = []
    if "race" in export:
        out.append(simexport.LeftOut(what="race", why=_LEFT_RACE))
    if "level" in export:
        why = _LEFT_LEVEL.format(level=fmt.format.level)
        out.append(simexport.LeftOut(what="level", why=why))
    if talents is None:
        why = _LEFT_PART.format(why=_reason(left_out, "talents"))
        out.append(simexport.LeftOut(what="talents", why=why))
    if gear is None:
        why = _LEFT_PART.format(why=_reason(left_out, "gear"))
        out.append(simexport.LeftOut(what="gear", why=why))
    ids = {name: game for game, name in fmt.classes.items()}
    page = page_name = picked = None
    carries: list[str] = []
    try:
        if not isinstance(klass, str) or klass not in ids:
            raise SimLinkError("the export names no class the sim has")
        if talents is not None and (
            not isinstance(talents, str)
            or not _TALENTS.fullmatch(talents)
            or talents.count("-") >= len(fmt.talents[klass].trees)
        ):
            raise SimLinkError("the talent string is not one the sim's link takes")
        items = gear.get("items") if isinstance(gear, Mapping) else None
        if gear is not None and not isinstance(items, list):
            raise SimLinkError("the gear is not a list of slots")
        held = {_GEAR: items is not None, _TALENT: talents is not None}
        categories = "".join(c for c in fmt.link.categories if held.get(c, False))
        if not categories:
            raise SimLinkError("the export holds neither gear nor talents to open in the sim")
        carries = [{_GEAR: "gear", _TALENT: "talents"}[c] for c in categories]
        data = encode_settings(ids[klass], talents, items, fmt)
        spec, page_name, picked = page_of(klass, talents, fmt)
        page = f"{klass}/{spec}"
        made = links.wowsims_sim(
            klass, spec, link_hash(data), categories=categories, version=version, sites=sites
        )
    except SimLinkError as exc:
        # No class, page or hash gives no link, with the site named; the
        # reason is what the export could not carry.
        refused = links.wowsims_sim(None, None, None, categories=None, version=version, sites=sites)
        assert isinstance(refused, links.NoLink)
        made = refused.model_copy(update={"why": str(exc)})
    if isinstance(made, links.Link):
        replaced = " and ".join(carries) + (_NOTE_GEAR if "gear" in carries else "")
        note = _NOTE.format(
            page=page_name,
            picked=picked,
            carried=" and ".join(carries),
            replaced=replaced,
            unknown=_NOTE_UNKNOWN if "gear" in carries else "",
        )
        return SimLink(
            url=made.url, why=None, site=made.site, site_name=made.site_name, label=made.label,
            carries=carries, page=page, page_name=page_name, picked=picked, left_out=out,
            note=note,
        )  # fmt: skip
    return SimLink(
        url=None, why=made.why, site=made.site, site_name=made.site_name, label=made.label,
        carries=[], page=None, page_name=None, picked=None, left_out=out,
        note=f"No Open in WoWSims link: {made.why}.",
    )  # fmt: skip
