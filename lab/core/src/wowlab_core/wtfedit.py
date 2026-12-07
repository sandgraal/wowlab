"""wtfedit: the bytes `addons disable|enable` and `cvar set` write (M25-41), and
those `binds coach --apply` and `macros fix --apply` write (M25-18).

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

import re
from collections.abc import Collection, Mapping, Sequence
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict

from wowlab_core import wtfconfig

__all__ = [
    "ADDON_STATES",
    "SETTABLE_CVARS",
    "UNBOUND",
    "AddonEdit",
    "BindingsEdit",
    "CVarEdit",
    "EditError",
    "EditedBinding",
    "LineChange",
    "MacrosEdit",
    "NewMacro",
    "edit_bindings",
    "edit_macros",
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


def _with_break[
    L: wtfconfig.AddonStateLine
    | wtfconfig.SetLine
    | wtfconfig.BindLine
    | wtfconfig.MacroHeaderLine
    | wtfconfig.MacroBodyLine
    | wtfconfig.MacroEndLine
    | wtfconfig.Unknown
](lines: list[L], ending: wtfconfig.Ending) -> bool:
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


# ─── bindings-cache.wtf and macros-cache.txt (M25-18) ────────────────────────
#
# The same rules as above (docs/LAB_PLAN.md §16.5 F2, L4): only the lines an
# edit names are rewritten, added or removed; every other line keeps its
# bytes, its ending and its place. A line the edit writes takes the ending of
# the file's last line that has one, or `default_ending` (CRLF, as every real
# bindings and macros file has it, LAB_FORMATS amendments of 2026-09-22) in a
# file with none; a last line with no break is first given it
# (`added_break`).

#: What a `bind` line says for a key with no binding: the client writes
#: `bind KEY NONE` (the 70888 capture's character file holds three).
UNBOUND = "NONE"


class EditedBinding(_Model):
    """One key an edit of `bindings-cache.wtf` changes."""

    key: str
    before: list[str]  # the actions of its `bind` lines as read, in file order; [] when none
    after: str  # the action every one of them now has (`UNBOUND` to clear the key)


class BindingsEdit(_Model):
    keys: list[EditedBinding]  # only the keys whose lines change
    changes: list[LineChange]
    added_break: bool
    changed: bool
    data: bytes  # the file's bytes after the edit; the input's when nothing changes


class NewMacro(_Model):
    """A record to add at the end of a `macros-cache.txt`."""

    version: str
    macro_id: str
    name: str
    icon: str
    body: str  # the macro text, lines joined by LF; "" for no body line


class MacrosEdit(_Model):
    added_break: bool
    changed: bool
    data: bytes


def _bind_line(key: str, action: str, ending: wtfconfig.Ending) -> wtfconfig.BindLine:
    """`bind KEY ACTION`, the action quoted when it holds a space (the
    `"CLICK frame:button"` form, LAB_FORMATS §6), or refused."""
    if not key or any(c in key for c in ' "\r\n\x00'):
        raise EditError(f"the key {key!r} cannot be written on a bind line")
    if not action or any(c in action for c in '"\r\n\x00') or action != action.strip(" "):
        raise EditError(f"the action {action!r} cannot be written on a bind line")
    shown = f'"{action}"' if " " in action else action
    try:
        line = wtfconfig.BindLine(text=_raw(f"bind {key} {shown}"), ending=ending)
    except ValueError as exc:
        raise EditError(f"bind {key} {action} cannot be written as a bind line") from exc
    if line.key != key or line.action != action:
        raise EditError(f"bind {key} {action} would not read back as written")
    return line


def edit_bindings(
    doc: wtfconfig.BindingsDocument,
    binds: Sequence[tuple[str, str]],
    *,
    default_ending: wtfconfig.Ending = b"\r\n",
) -> BindingsEdit:
    """`doc` with each `(key, action)` of `binds` in force: every `bind` line
    of that key (compared exactly, as the client writes keys) gets the
    action, or one `bind` line is appended when there is none. `UNBOUND`
    clears the key, as the client writes a cleared key. A key named twice is
    refused; a line already saying the action is left as it is."""
    wanted: dict[str, str] = {}
    for key, action in binds:
        if key in wanted:
            raise EditError(f"the key {key} is edited twice")
        _bind_line(key, action, b"")
        wanted[key] = action
    lines: list[wtfconfig.BindLine | wtfconfig.Unknown] = list(doc.lines)
    before: dict[str, list[str]] = {k: [] for k in wanted}
    changes: list[LineChange] = []
    touched: set[str] = set()
    for b in doc.bindings:
        if b.key not in wanted:
            continue
        before[b.key].append(b.action)
        if b.action != wanted[b.key]:
            new = _bind_line(b.key, wanted[b.key], lines[b.index].ending)
            lines[b.index] = new
            changes.append(
                LineChange(
                    line=b.index + 1, before=_text(doc.lines[b.index].text), after=_text(new.text)
                )
            )
            touched.add(b.key)
    added_break = False
    for key, action in wanted.items():
        if before[key]:
            continue
        ending = _ending(lines, default_ending)
        added_break = _with_break(lines, ending) or added_break
        new = _bind_line(key, action, ending)
        lines.append(new)
        changes.append(LineChange(line=len(lines), before=None, after=_text(new.text)))
        touched.add(key)
    if not changes:
        return BindingsEdit(
            keys=[], changes=[], added_break=False, changed=False, data=doc.to_bytes()
        )
    edited = wtfconfig.BindingsDocument(lines=tuple(lines), bom=doc.bom)
    data = edited.to_bytes()
    again = wtfconfig.parse_bindings(data)
    if again.to_bytes() != data or again.bom != doc.bom:
        raise AssertionError("the edited bindings file does not read back as written")
    if any(b.action != wanted[b.key] for b in again.bindings if b.key in wanted):
        raise AssertionError("the edited bindings file does not say what the edit asks")
    _check_others(doc.lines, again.lines, changes, added_break)
    return BindingsEdit(
        keys=[
            EditedBinding(key=k, before=before[k], after=a)
            for k, a in wanted.items()
            if k in touched
        ],
        changes=changes,
        added_break=added_break,
        changed=True,
        data=data,
    )


_END = b"END"
_VER_LIKE = re.compile(rb"VER\s+[0-9]")


def _body_lines(body: str, ending: wtfconfig.Ending) -> list[wtfconfig.MacroBodyLine]:
    """`body` (lines joined by LF) as body lines; "" is no line."""
    if body == "":
        return []
    out: list[wtfconfig.MacroBodyLine] = []
    for k, text in enumerate(body.split("\n")):
        raw = _raw(text)
        # The file's own grammar ends a record only at a line that is exactly
        # END; a reader that trims, or that takes a `VER <n>` line as a new
        # record, must not find one in a body either (a second line of
        # defence behind the proposal validator's `macro-body` rule).
        if raw.strip() == _END or _VER_LIKE.match(raw.strip()) or b"\r" in raw:
            what = "two lines" if b"\r" in raw else "the end of the record or a new one"
            raise EditError(
                f"body line {k + 1} cannot be written: a macro file could read it as {what}"
            )
        out.append(wtfconfig.MacroBodyLine(text=raw, ending=ending))
    return out


def _header_line(m: NewMacro, ending: wtfconfig.Ending) -> wtfconfig.MacroHeaderLine:
    for field, value in (("version", m.version), ("icon", m.icon)):
        if not value or any(c in value for c in ' "\r\n'):
            raise EditError(f"the {field} {value!r} cannot be written on a VER line")
    if any(c in m.name for c in '"\r\n'):
        raise EditError(f"the name {m.name!r} cannot be written on a VER line")
    try:
        line = wtfconfig.MacroHeaderLine(
            text=_raw(f'VER {m.version} {m.macro_id} "{m.name}" "{m.icon}"'), ending=ending
        )
    except ValueError as exc:
        raise EditError(f"the macro {m.macro_id!r} cannot be written as a VER line") from exc
    if (line.version, line.macro_id, line.name, line.icon) != (
        m.version,
        m.macro_id,
        m.name,
        m.icon,
    ):
        raise EditError(f"the macro {m.macro_id!r} would not read back as written")
    return line


def _new_body(
    doc: wtfconfig.MacrosDocument, m: wtfconfig.Macro, body: str, ending: wtfconfig.Ending
) -> list[wtfconfig.MacroBodyLine]:
    """The new body lines of `m`: a line whose text is unchanged at its place
    keeps its bytes and ending; a changed line keeps the ending of the line it
    replaces; a line past the old body takes `ending`."""
    old = [
        line
        for line in doc.lines[m.header_index + 1 : m.header_index + 1 + len(m.body_lines)]
        if isinstance(line, wtfconfig.MacroBodyLine)
    ]
    if len(old) != len(m.body_lines):
        raise AssertionError(f"macro {m.macro_id}: its body is not where it was read")
    out: list[wtfconfig.MacroBodyLine] = []
    for k, line in enumerate(_body_lines(body, ending)):
        if k >= len(old):
            out.append(line)
        elif old[k].text == line.text:
            out.append(old[k])
        else:
            out.append(wtfconfig.MacroBodyLine(text=line.text, ending=old[k].ending))
    return out


def edit_macros(
    doc: wtfconfig.MacrosDocument,
    *,
    sets: Mapping[str, str] | None = None,
    removes: Collection[str] = (),
    adds: Sequence[NewMacro] = (),
    default_ending: wtfconfig.Ending = b"\r\n",
) -> MacrosEdit:
    """`doc` with the body of each record `sets` names (by its id as the `VER`
    line writes it) replaced, each record `removes` names taken out whole
    (`VER` to `END`), and each of `adds` appended at the end of the file in
    order. A changed record keeps its `VER` and `END` lines, and every body
    line whose text is unchanged at its place. An id must name exactly one
    complete record; an added id must name none."""
    sets = dict(sets or {})
    removing = set(removes)
    if removing & set(sets):
        raise EditError("a macro is both changed and removed")
    by_id: dict[str, list[wtfconfig.Macro]] = {}
    for m in doc.macros:
        by_id.setdefault(m.macro_id, []).append(m)
    for macro_id in [*sets, *sorted(removing)]:
        found = by_id.get(macro_id, [])
        if len(found) != 1:
            why = "no record" if not found else f"{len(found)} records"
            raise EditError(f"the macro id {macro_id!r} names {why} in this file")
        if not found[0].complete:
            raise EditError(f"the macro {macro_id} has no END line, so it is not edited")
    taken = set(by_id)
    for new in adds:
        if new.macro_id in taken:
            raise EditError(f"the new macro's id {new.macro_id} is already in this file")
        taken.add(new.macro_id)
    if not sets and not removing and not adds:
        return MacrosEdit(added_break=False, changed=False, data=doc.to_bytes())
    ending = _ending(doc.lines, default_ending)
    lines: list[
        wtfconfig.MacroHeaderLine
        | wtfconfig.MacroBodyLine
        | wtfconfig.MacroEndLine
        | wtfconfig.Unknown
    ] = []
    current: str | None = None
    for line in doc.lines:
        if isinstance(line, wtfconfig.MacroHeaderLine):
            current = line.macro_id
            if current not in removing:
                lines.append(line)
        elif isinstance(line, wtfconfig.MacroBodyLine):
            if current not in removing and current not in sets:
                lines.append(line)
        elif isinstance(line, wtfconfig.MacroEndLine):
            if current in sets:
                lines.extend(_new_body(doc, by_id[current][0], sets[current], line.ending))
            if current not in removing:
                lines.append(line)
            current = None
        else:
            lines.append(line)
    added_break = False
    for new in adds:
        added_break = _with_break(lines, ending) or added_break
        lines.append(_header_line(new, ending))
        lines.extend(_body_lines(new.body, ending))
        lines.append(wtfconfig.MacroEndLine(text=_END, ending=ending))
    data = wtfconfig.MacrosDocument(lines=tuple(lines), bom=doc.bom).to_bytes()
    _check_macros(doc, data, sets, removing, adds)
    return MacrosEdit(added_break=added_break, changed=data != doc.to_bytes(), data=data)


def _check_macros(
    doc: wtfconfig.MacrosDocument,
    data: bytes,
    sets: Mapping[str, str],
    removing: Collection[str],
    adds: Sequence[NewMacro],
) -> None:
    """The records as promised: the kept ones in their order (the changed
    ones with the new body), the added ones after them, and every line
    outside a record unchanged in order."""
    again = wtfconfig.parse_macros(data)
    if again.to_bytes() != data or again.bom != doc.bom:
        raise AssertionError("the edited macros file does not read back as written")

    def lines_of(body: str) -> tuple[str, ...]:
        return tuple(body.split("\n")) if body else ()

    expected = [
        (m.version, m.macro_id, m.name, m.icon, lines_of(sets[m.macro_id]), True)
        if m.macro_id in sets
        else (m.version, m.macro_id, m.name, m.icon, m.body_lines, m.complete)
        for m in doc.macros
        if m.macro_id not in removing
    ]
    expected += [(n.version, n.macro_id, n.name, n.icon, lines_of(n.body), True) for n in adds]
    got = [(m.version, m.macro_id, m.name, m.icon, m.body_lines, m.complete) for m in again.macros]
    if got != expected:
        raise AssertionError("the edited macros file does not hold the records it should")
    outside = [line.raw for line in doc.lines if isinstance(line, wtfconfig.Unknown)]
    if [line.raw for line in again.lines if isinstance(line, wtfconfig.Unknown)] != outside:
        raise AssertionError("the edit changed a line outside every macro record")
