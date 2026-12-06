"""wtfedit: the bytes `addons disable|enable` and `cvar set` write (M25-41).

Pure functions over one parsed document (`wtfconfig.parse_addons`,
`wtfconfig.parse_config`, both lossless, L4). Nothing here opens or writes
a file: the commands hand the bytes to `guard` (L2, ADR-0021).

What an edit changes, and nothing else:

- **A line already there.** Every typed line naming the addon (ASCII case
  folded, as `AddonsDocument.state_of` compares) or setting the CVar
  (`wtfconfig.fold_name`) gets the new state word or value. The name keeps
  the spelling the file has, the line keeps its ending and its place, and
  every other line is unchanged byte for byte. Every such line, not only
  the last: a file that names an addon twice then says one thing.
- **No such line.** One line is appended, in the grammar the parser reads
  (`<addon>: <state>`, `SET <name> "<value>"`), with the ending the file's
  last line break uses (CRLF in every real `AddOns.txt`, LF in every real
  `Config.wtf`; `default_ending` for a file with no break). A last line with
  no break first gets that ending, so the appended line is a line of its
  own; that is the only change to an existing line's bytes, and the plan
  says so (`added_break`).
- **Nothing to change.** When every naming line already says the new word,
  the edit returns the document's own bytes and `changed` is False.

Each edit checks what it promises on the bytes it would write: they parse
back to exactly those bytes, the target reads as asked, and every line not
named above is the same line in the same place.

Which `AddOns.txt` the client reads when a character has two, and whether
it keeps an offline edit, are **[verify]** (`docs/LAB_FORMATS.md`, AddOns.txt
amendments; `docs/LAB_FILE_MAP.md`). The CVar behind the client's "Load out of
date AddOns" box is believed to be `checkAddonVersion` (`"0"` loads them)
from the retail client's settings. Its name, its default (`"1"`), that it is
machine-wide, that the Forever client reads it from `Config.wtf` and that it
survives a patch are all **[verify]**: no capture sets it, and the only
related line in this game's files is `SET lastAddonVersion "16001"`
(`fixtures/macos-70888/forever/WTF/Config.wtf`, line 125).
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict

from wowlab_core import wtfconfig

__all__ = [
    "ADDON_STATES",
    "SETTABLE_CVARS",
    "AddonEdit",
    "CVarEdit",
    "EditError",
    "LineChange",
    "set_addon_state",
    "set_cvar",
]

AddonStateWord = Literal["enabled", "disabled"]

#: The two state words the command writes (`enabled` and `disabled` are both
#: in the real `AddOns.txt` of the 70888 capture).
ADDON_STATES: tuple[AddonStateWord, ...] = ("enabled", "disabled")

#: The CVars `cvar set` may write, each with the values it may take. One for
#: now (M25-41): the client's "Load out of date AddOns" box, `"0"` ticked
#: (out-of-date addons load) and `"1"` the client's default (they are
#: skipped). A CVar name is not a flavor fact (L6).
SETTABLE_CVARS: dict[str, tuple[str, ...]] = {"checkAddonVersion": ("0", "1")}


class EditError(ValueError):
    """An edit the grammar cannot hold (a name with `:` or a line break, a
    value with `"`), refused before any bytes are built."""


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class LineChange(_Model):
    """One line the edit changes or appends, as text (UTF-8, surrogateescape)."""

    line: int  # 1-based, in the edited file
    before: str | None  # None: an appended line
    after: str


class AddonEdit(_Model):
    addon: str  # the name as the edited file spells it
    state: AddonStateWord
    previous: list[str]  # the state words the file had for it, in file order; [] when unlisted
    changes: list[LineChange]
    added_break: bool  # the file's last line had no break and was given one
    changed: bool
    data: bytes  # the file's bytes after the edit; the input's when nothing changes


class CVarEdit(_Model):
    name: str  # as the edited file spells it
    value: str
    previous: list[str]  # the values the file's SET lines had for it; [] when unset
    changes: list[LineChange]
    added_break: bool
    changed: bool
    data: bytes


class _Line(Protocol):
    @property
    def text(self) -> bytes: ...
    @property
    def ending(self) -> wtfconfig.Ending: ...


def _text(raw: bytes) -> str:
    return raw.decode("utf-8", "surrogateescape")


def _raw(text: str) -> bytes:
    return text.encode("utf-8", "surrogateescape")


def _ending(lines: Sequence[_Line], default: wtfconfig.Ending) -> wtfconfig.Ending:
    """The ending of the file's last line that has one, else `default`."""
    for line in reversed(lines):
        if line.ending:
            return line.ending
    return default


def _with_break[L: wtfconfig.AddonStateLine | wtfconfig.SetLine | wtfconfig.Unknown](
    lines: list[L], ending: wtfconfig.Ending
) -> bool:
    """Give a last line with no break `ending`, in place; whether it did."""
    if not lines or lines[-1].ending != b"":
        return False
    last = lines[-1]
    try:
        lines[-1] = type(last)(text=last.text, ending=ending)
    except ValueError as exc:  # a last line ending in a lone CR, before an LF break
        raise EditError(
            "the file's last line has no line break and ends in a carriage return, so a "
            "line cannot be added after it without changing what it says"
        ) from exc
    return True


def set_addon_state(
    doc: wtfconfig.AddonsDocument,
    addon: str,
    state: AddonStateWord,
    *,
    default_ending: wtfconfig.Ending = b"\r\n",
) -> AddonEdit:
    """`doc` with `addon` set to `state` (see the module docstring)."""
    if state not in ADDON_STATES:
        raise EditError(f"the state is one of {', '.join(ADDON_STATES)}, not {state!r}")
    raw_state = _raw(state)
    folded = wtfconfig.fold_name(addon)
    lines: list[wtfconfig.AddonStateLine | wtfconfig.Unknown] = list(doc.lines)
    naming = [s for s in doc.states if wtfconfig.fold_name(s.name) == folded]
    changes: list[LineChange] = []
    added_break = False
    if naming:
        name = naming[-1].name
        for s in naming:
            if s.state == state:
                continue
            new_text = _raw(s.name) + b": " + raw_state
            lines[s.index] = wtfconfig.AddonStateLine(text=new_text, ending=lines[s.index].ending)
            changes.append(
                LineChange(
                    line=s.index + 1, before=_text(doc.lines[s.index].text), after=_text(new_text)
                )
            )
    else:
        name = addon
        new_text = _raw(addon) + b": " + raw_state
        try:
            new_line = wtfconfig.AddonStateLine(text=new_text, ending=b"")
        except ValueError as exc:
            raise EditError(f"{addon!r} cannot be written as an AddOns.txt line") from exc
        ending = _ending(lines, default_ending)
        added_break = _with_break(lines, ending)
        lines.append(wtfconfig.AddonStateLine(text=new_line.text, ending=ending))
        changes.append(LineChange(line=len(lines), before=None, after=_text(new_text)))
    previous = [s.state for s in naming]
    if not changes:
        return AddonEdit(
            addon=name,
            state=state,
            previous=previous,
            changes=[],
            added_break=False,
            changed=False,
            data=doc.to_bytes(),
        )
    edited = wtfconfig.AddonsDocument(lines=tuple(lines))
    data = edited.to_bytes()
    _check_addons(doc, data, addon, state, changes, added_break)
    return AddonEdit(
        addon=name,
        state=state,
        previous=previous,
        changes=changes,
        added_break=added_break,
        changed=True,
        data=data,
    )


def _check_addons(
    doc: wtfconfig.AddonsDocument,
    data: bytes,
    addon: str,
    state: str,
    changes: Sequence[LineChange],
    added_break: bool,
) -> None:
    again = wtfconfig.parse_addons(data)
    if again.to_bytes() != data:
        raise AssertionError("the edited AddOns.txt does not read back as written")
    folded = wtfconfig.fold_name(addon)
    naming = [s for s in again.states if wtfconfig.fold_name(s.name) == folded]
    if not naming or any(s.state != state for s in naming):
        raise AssertionError(f"the edited AddOns.txt does not say {addon}: {state}")
    _check_others(doc.lines, again.lines, changes, added_break)


def set_cvar(
    doc: wtfconfig.ConfigDocument,
    name: str,
    value: str,
    *,
    default_ending: wtfconfig.Ending = b"\n",
) -> CVarEdit:
    """`doc` with the CVar `name` set to `value` (see the module docstring).
    Only the names and values of `SETTABLE_CVARS` are written."""
    allowed = {wtfconfig.fold_name(k): (k, v) for k, v in SETTABLE_CVARS.items()}
    known = allowed.get(wtfconfig.fold_name(name))
    if known is None:
        raise EditError(f"wowlab sets only {', '.join(SETTABLE_CVARS)}, not {name!r}")
    canonical, values = known
    if value not in values:
        raise EditError(f"{canonical} is one of {', '.join(values)}, not {value!r}")
    raw_value = _raw(value)
    folded = wtfconfig.fold_name(canonical)
    lines: list[wtfconfig.SetLine | wtfconfig.Unknown] = list(doc.lines)
    naming = [c for c in doc.cvars if wtfconfig.fold_name(c.name) == folded]
    changes: list[LineChange] = []
    added_break = False
    if naming:
        spelled = naming[-1].name
        for c in naming:
            if c.value == value:
                continue
            new_text = b"SET " + _raw(c.name) + b' "' + raw_value + b'"'
            lines[c.index] = wtfconfig.SetLine(text=new_text, ending=lines[c.index].ending)
            changes.append(
                LineChange(
                    line=c.index + 1, before=_text(doc.lines[c.index].text), after=_text(new_text)
                )
            )
    else:
        spelled = canonical
        new_text = b"SET " + _raw(canonical) + b' "' + raw_value + b'"'
        ending = _ending(lines, default_ending)
        added_break = _with_break(lines, ending)
        lines.append(wtfconfig.SetLine(text=new_text, ending=ending))
        changes.append(LineChange(line=len(lines), before=None, after=_text(new_text)))
    previous = [c.value for c in naming]
    if not changes:
        return CVarEdit(
            name=spelled,
            value=value,
            previous=previous,
            changes=[],
            added_break=False,
            changed=False,
            data=doc.to_bytes(),
        )
    edited = wtfconfig.ConfigDocument(lines=tuple(lines), bom=doc.bom)
    data = edited.to_bytes()
    again = wtfconfig.parse_config(data)
    if again.to_bytes() != data:
        raise AssertionError("the edited Config.wtf does not read back as written")
    if again.get(canonical) is None or any(
        c.value != value for c in again.cvars if wtfconfig.fold_name(c.name) == folded
    ):
        raise AssertionError(f"the edited Config.wtf does not set {canonical} to {value}")
    if again.bom != doc.bom:
        raise AssertionError("the edit changed the file's byte order mark")
    _check_others(doc.lines, again.lines, changes, added_break)
    return CVarEdit(
        name=spelled,
        value=value,
        previous=previous,
        changes=changes,
        added_break=added_break,
        changed=True,
        data=data,
    )


def _check_others(
    old: Sequence[_Line],
    new: Sequence[_Line],
    changes: Sequence[LineChange],
    added_break: bool,
) -> None:
    """Every line the edit does not name is the same line in the same place."""
    changed = {c.line - 1 for c in changes if c.before is not None}
    appended = sum(1 for c in changes if c.before is None)
    if len(new) != len(old) + appended:
        raise AssertionError("the edit added or removed a line it does not name")
    for i, (a, b) in enumerate(zip(old, new, strict=False)):
        if i in changed:
            if a.ending != b.ending:
                raise AssertionError(f"the edit changed line {i + 1}'s ending")
            continue
        last_given_break = added_break and i == len(old) - 1
        if a.text != b.text or (a.ending != b.ending and not last_given_break):
            raise AssertionError(f"the edit changed line {i + 1}, which it does not name")
