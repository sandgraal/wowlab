"""proposalwrite: what a validated proposal writes (M25-18, docs/LAB_PLAN.md §16.5 F2).

The plan between `wowlab_core.proposal` (which validates a proposal and is
load-bearing: called here, never changed) and `guard` (which writes): from
the changes of an `ok` verdict and the files as read, the new bytes of the
character's `bindings-cache.wtf` and of each `macros-cache.txt` a change
names, through the lossless writers in `wtfedit` (L4: only the lines a
change names are rewritten). Pure: nothing here opens or writes a file
(L1, L2). `wowlab binds coach --apply` and `wowlab macros fix --apply` hand
the bytes to one `guard` transaction.

What a change becomes:

- `bind KEY COMMAND`: every `bind` line of KEY says COMMAND, or one is
  appended. `unbind KEY`: the same with `NONE`, as the client writes a
  cleared key (`wtfedit.UNBOUND`); that this also clears the game's default
  for the key is **[verify]**. Both go to the one bindings file the caller
  chose.
- `macro set`: the record keeps its `VER` line, its place and its `END`; its
  body becomes the new text (unchanged lines keep their bytes).
- `macro remove`: the record goes, `VER` to `END`. The client numbers
  macros by their place in the file (LAB_FORMATS §7, 2026-11-12), and an
  action slot holds a macro by that number (`labaddon.ActionSlot`), so a
  removal that would move any later macro of its file is refused: the
  player deletes it in the game, which moves the buttons too.
- `macro add`: a record appended at the end of its scope's file, refused
  past the scope's limit (`CHARACTER_MACROS`; the account's from the
  record). The game sorts a file when it saves it (blank names first, then
  by name, as the 70888 capture shows, **[verify]**), so a new macro whose
  name does not sort last moves the later ones up one place at the game's
  next save; the plan marks such a file `renumbered`, and so a file with
  both a removal and an add, where the new macro can take the removed one's
  place. Its id is one more than the highest
  id in that file, or the first id of its scope as the captures show them
  when the file has none (`0000000000000001` for the account,
  `0100000000000001` for a character; **[verify]** that the client accepts
  an id it did not choose). Its `VER` version is the one the file's records
  use (`3` in every capture, the default for an empty file), its icon
  `134400`, the icon the client gave a new macro in the 70888 capture
  (believed to be the question mark, "use the spell's icon", **[verify]**).

A file a change needs that does not exist is not created: the plan is
refused, since whether the client reads a file it did not write is not
known. A `patch` change is not this module's (ADR-0044).
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from wowlab_core import labaddon, macrocheck, proposal, wtfconfig, wtfedit

__all__ = [
    "ACCOUNT_FIRST_ID",
    "CHARACTER_FIRST_ID",
    "CHARACTER_MACROS",
    "NEW_MACRO_ICON",
    "NEW_MACRO_VERSION",
    "BindPlanned",
    "FileRead",
    "FileWrite",
    "MacroPlanned",
    "PlanError",
    "PlannedFile",
    "WritePlan",
    "character",
    "plan",
    "read_digest",
    "write_digest",
]

MacroScope = Literal["account", "character"]

# The first macro id of each scope in the captures (LAB_FORMATS §7,
# amendments of 2026-09-22 and 2026-11-12); used only when the file has none.
ACCOUNT_FIRST_ID = 0x0000000000000001
CHARACTER_FIRST_ID = 0x0100000000000001
#: How many macros a character's set holds: the client's
#: `Constants.MacroConsts.MAX_CHARACTER_MACROS` (LAB_FORMATS §7, amended
#: 2026-11-23). The account's count comes from the lab-addon record.
CHARACTER_MACROS = 30
NEW_MACRO_ICON = "134400"
NEW_MACRO_VERSION = "3"


class PlanError(ValueError):
    """A validated proposal that cannot be written as it stands: a file it
    needs is missing, or a writer refused a change."""


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class FileRead(_Model):
    """A file the plan reads: its path relative to the flavor folder, and its
    bytes as read (None when it does not exist)."""

    path: str
    data: bytes | None = Field(default=None, exclude=True)


class PlannedFile(_Model):
    """One file the plan replaces, as a report shows it."""

    path: str  # relative to the flavor folder
    kind: Literal["bindings", "macros"]
    before_sha256: str  # as read when the plan was made; the transaction refuses another
    after_sha256: str
    size: int
    added_break: bool  # the file's last line had no break and was given one


class FileWrite(PlannedFile):
    """One file the plan replaces, with the bytes it writes."""

    data: bytes

    def shown(self) -> PlannedFile:
        return PlannedFile.model_validate(self.model_dump(exclude={"data"}))


class BindPlanned(_Model):
    key: str
    before: list[str]  # what the file's lines for the key said; [] when it had none
    after: str  # the command, or NONE for an unbind


class MacroPlanned(_Model):
    op: Literal["macro set", "macro add", "macro remove"]
    scope: MacroScope
    id: str
    name: str
    file: str
    before: list[str] | None  # body lines as read; None for an add
    after: list[str] | None  # body lines as written; None for a remove


class WritePlan(_Model):
    binds: list[BindPlanned]
    macros: list[MacroPlanned]
    files: list[FileWrite]  # only the files whose bytes change
    renumbered: list[str]  # files where an added macro moves later ones at the next save


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def read_digest(proposal_bytes: bytes, files: Sequence[FileRead]) -> str:
    """The SHA-256 that pins what a plan was made from: the proposal and
    every file read for it (absent ones as absent), in order."""
    doc = {
        "proposal": _sha(proposal_bytes),
        "files": [[f.path, None if f.data is None else _sha(f.data)] for f in files],
    }
    return _sha(json.dumps(doc, sort_keys=True, separators=(",", ":")).encode("ascii"))


def write_digest(files: Sequence[FileWrite]) -> str:
    """The SHA-256 that pins what a plan writes: each path and the digest of
    its new bytes, in order."""
    doc = [[f.path, f.after_sha256] for f in files]
    return _sha(json.dumps(doc, separators=(",", ":")).encode("ascii"))


def character(
    name: str, record: labaddon.CharDB, macros: Sequence[macrocheck.SourceMacro]
) -> proposal.Character:
    """What `proposal.validate` checks against, from the character's
    lab-addon record (the binding commands its `bindings` section lists, the
    spells its spellbook names) and the macros as read. The record lists no
    frame a `/click` may name, so every `/click` a proposal adds is code."""
    commands: frozenset[str] = frozenset()
    spells: frozenset[str] = frozenset()
    if isinstance(record, labaddon.CharDBV3):
        if isinstance(record.bindings, labaddon.Bindings):
            commands = frozenset(b.command for b in record.bindings.list_)
        if isinstance(record.spellbook, labaddon.Spellbook):
            book = record.spellbook
            spell_type = (book.item_types or {}).get("Spell")
            spells = frozenset(
                i.spell_name
                for i in book.list_
                if i.spell_name is not None and (spell_type is None or i.type == spell_type)
            )
    return proposal.Character(
        name=name, binding_commands=commands, spells=spells, macros=tuple(macros)
    )


def _doc_macros(data: bytes | None) -> wtfconfig.MacrosDocument:
    return wtfconfig.parse_macros(data or b"")


def _next_ids(doc: wtfconfig.MacrosDocument, scope: MacroScope, count: int) -> list[str]:
    ids = [int(m.macro_id, 16) for m in doc.macros]
    first = (
        max(ids) + 1 if ids else (ACCOUNT_FIRST_ID if scope == "account" else CHARACTER_FIRST_ID)
    )
    width = max([16, *(len(m.macro_id) for m in doc.macros)])
    return [f"{first + k:0{width}X}" for k in range(count)]


def _version(doc: wtfconfig.MacrosDocument) -> str:
    versions = {m.version for m in doc.macros}
    return versions.pop() if len(versions) == 1 else NEW_MACRO_VERSION


def _sort_key(name: str) -> tuple[int, str]:
    """Where the game puts a macro when it saves the file: blank names first,
    then by name without case (the order of the 70888 capture, LAB_FORMATS
    §7 as amended 2026-11-12; the exact comparison is [verify])."""
    return (0, "") if not name.strip() else (1, name.casefold())


def _lines(body: str) -> list[str]:
    return body.split("\n") if body else []


def plan(
    changes: Sequence[proposal.Change],
    *,
    bindings: FileRead | None,
    macros: Mapping[MacroScope, FileRead],
    limits: Mapping[MacroScope, int] | None = None,
) -> WritePlan:
    """The writes for `changes` (an `ok` verdict's): `bindings` is the one
    bindings file the caller chose (None when there is no bind change),
    `macros` the macros file of each scope, `limits` how many macros the game
    holds in each scope (`CHARACTER_MACROS` for a character when not given;
    the account's from the caller)."""
    limits = {"character": CHARACTER_MACROS, **(limits or {})}
    binds: list[tuple[str, str]] = []
    sets: dict[MacroScope, dict[str, str]] = {"account": {}, "character": {}}
    removes: dict[MacroScope, list[str]] = {"account": [], "character": []}
    adds: dict[MacroScope, list[proposal.MacroAddChange]] = {"account": [], "character": []}
    for change in changes:
        if isinstance(change, proposal.BindChange):
            binds.append((change.key, change.command))
        elif isinstance(change, proposal.UnbindChange):
            binds.append((change.key, wtfedit.UNBOUND))
        elif isinstance(change, proposal.MacroSetChange):
            sets[change.scope][change.id] = change.body
        elif isinstance(change, proposal.MacroRemoveChange):
            removes[change.scope].append(change.id)
        elif isinstance(change, proposal.MacroAddChange):
            adds[change.scope].append(change)
        else:
            raise PlanError("a patch is not applied by this command")
    files: list[FileWrite] = []
    planned_binds: list[BindPlanned] = []
    if binds:
        if bindings is None or bindings.data is None:
            where = bindings.path if bindings is not None else "bindings-cache.wtf"
            raise PlanError(
                f"there is no {where}: change one key binding in the game, log out, and try again"
            )
        bdoc = wtfconfig.parse_bindings(bindings.data)
        try:
            bedit = wtfedit.edit_bindings(bdoc, binds)
        except wtfedit.EditError as exc:
            raise PlanError(str(exc)) from exc
        had = {k.key: k.before for k in bedit.keys}
        current: dict[str, list[str]] = {}
        for b in bdoc.bindings:
            current.setdefault(b.key, []).append(b.action)
        planned_binds = [
            BindPlanned(key=k, before=had.get(k, current.get(k, [])), after=a) for k, a in binds
        ]
        if bedit.changed:
            files.append(
                _write(bindings.path, "bindings", bindings.data, bedit.data, bedit.added_break)
            )
    planned_macros: list[MacroPlanned] = []
    renumbered: list[str] = []
    for scope in ("account", "character"):
        if not (sets[scope] or removes[scope] or adds[scope]):
            continue
        source = macros.get(scope)
        if source is None or source.data is None:
            where = source.path if source is not None else f"the {scope} macros-cache.txt"
            raise PlanError(
                f"there is no {where}: make one {scope} macro in the game, log out, and try again"
            )
        doc = _doc_macros(source.data)
        gone = set(removes[scope])
        kept = [m for m in doc.macros if m.macro_id not in gone]
        for macro_id in removes[scope]:
            at = next((m.header_index for m in doc.macros if m.macro_id == macro_id), None)
            moved = [m for m in kept if at is not None and m.header_index > at]
            if moved:
                raise PlanError(
                    f"removing the {scope} macro {macro_id} would move the {len(moved)} "
                    "macro(s) after it one place earlier, and an action button holds a macro by "
                    "its place: delete it in the game instead"
                )
        limit = limits.get(scope)
        if adds[scope] and limit is not None and len(kept) + len(adds[scope]) > limit:
            raise PlanError(
                f"the game holds at most {limit} {scope} macros; this file has {len(kept)} "
                f"after the removals, so {len(adds[scope])} more do not fit"
            )
        ids = _next_ids(doc, scope, len(adds[scope]))
        version = _version(doc)
        new = [
            wtfedit.NewMacro(
                version=version, macro_id=i, name=a.name, icon=NEW_MACRO_ICON, body=a.body
            )
            for i, a in zip(ids, adds[scope], strict=True)
        ]
        try:
            edit = wtfedit.edit_macros(doc, sets=sets[scope], removes=removes[scope], adds=new)
        except wtfedit.EditError as exc:
            raise PlanError(f"{source.path}: {exc}") from exc
        by_id = {m.macro_id: m for m in doc.macros}
        for macro_id, body in sets[scope].items():
            m = by_id[macro_id]
            planned_macros.append(
                MacroPlanned(
                    op="macro set",
                    scope=scope,
                    id=macro_id,
                    name=m.name,
                    file=source.path,
                    before=list(m.body_lines),
                    after=_lines(body),
                )
            )
        for macro_id in removes[scope]:
            m = by_id[macro_id]
            planned_macros.append(
                MacroPlanned(
                    op="macro remove",
                    scope=scope,
                    id=macro_id,
                    name=m.name,
                    file=source.path,
                    before=list(m.body_lines),
                    after=None,
                )
            )
        for n in new:
            planned_macros.append(
                MacroPlanned(
                    op="macro add",
                    scope=scope,
                    id=n.macro_id,
                    name=n.name,
                    file=source.path,
                    before=None,
                    after=_lines(n.body),
                )
            )
        # The game sorts a file's macros when it next saves them (blank names
        # first, then by name); a new macro that does not sort after every
        # other moves those after it up one place [verify].
        order = [_sort_key(m.name) for m in kept]
        if gone and new:
            # A removal and an add in one file: the new macro takes a removed
            # one's place, so a button that held the removed macro may show it.
            renumbered.append(source.path)
            new_to_sort: list[wtfedit.NewMacro] = []
        else:
            new_to_sort = new
        for n in new_to_sort:
            key = _sort_key(n.name)
            if any(k >= key for k in order):
                renumbered.append(source.path)
                break
            order.append(key)
        if edit.changed:
            files.append(_write(source.path, "macros", source.data, edit.data, edit.added_break))
    return WritePlan(binds=planned_binds, macros=planned_macros, files=files, renumbered=renumbered)


def _write(
    path: str, kind: Literal["bindings", "macros"], before: bytes, after: bytes, added_break: bool
) -> FileWrite:
    return FileWrite(
        path=path,
        kind=kind,
        before_sha256=_sha(before),
        after_sha256=_sha(after),
        size=len(after),
        added_break=added_break,
        data=after,
    )
