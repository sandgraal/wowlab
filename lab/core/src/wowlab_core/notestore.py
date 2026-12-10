"""notestore: the note a player keeps for each of their characters (M25-15).

Free text the player writes about one character ("farm Ironforge for the
cloak", "bank alt for herbs"), saved by `wowlab char note set` and shown on
the character page under the banner. wowlab only keeps and shows it; it is
never read as anything but text.

One small file, ``<user data>/wowlab/notes.json``, never in an install (L1):
the folder is refused, before and after it is created, when it or any
folder above it holds ``.build.info`` or ``.flavor.info``. A character is
keyed as `linkstore` keys it: the flavor folder, the account folder and the
character as the `char` commands name it (``<realm or digits folder>/
<character folder>``). A character keeps one note; a new one replaces it.

A note is at most ``MAX_NOTE_CHARS`` characters, not empty, and holds no
control character but a line break or a tab; a Windows line break (``\\r\\n``)
or a lone ``\\r`` is kept as ``\\n`` (`clean`). The text is otherwise kept
exactly as given, so what `set` saves is what `show` prints.

The file is written whole, under a temporary name beside it, then renamed
over it: it is the old file or the new one, never half of either. Two
writes at the same moment: the later rename wins. Reading is bounded: a
file over ``MAX_STORE_BYTES`` is refused unread.
"""

from __future__ import annotations

import json
import os
import stat
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

import platformdirs
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from wowlab_core.errors import WowlabError
from wowlab_core.linkstore import CharacterKey
from wowlab_core.lookstore import LookLocationError, refuse_install
from wowlab_core.snapshot import make_private_dirs

__all__ = [
    "MAX_CHARACTERS",
    "MAX_NOTE_CHARS",
    "MAX_STORE_BYTES",
    "STORE_FORMAT",
    "CharacterKey",
    "CharacterNote",
    "NoteError",
    "NoteFile",
    "NoteStoreError",
    "Stored",
    "clean",
    "clear",
    "default_path",
    "note_for",
    "read",
    "save",
    "write",
]

STORE_FORMAT: Literal[1] = 1
MAX_NOTE_CHARS = 2000
MAX_CHARACTERS = 1000
# Every note at its longest, each character written as a `\uXXXX` escape
# (the file is ASCII), with room for the keys: about 13 MB. A file past it
# was not written by wowlab.
MAX_STORE_BYTES = 16 * 1024 * 1024
_ALLOWED_CONTROLS = frozenset("\n\t")


class NoteStoreError(WowlabError):
    """The saved notes cannot be read or written."""


class NoteError(WowlabError, ValueError):
    """A note wowlab does not keep: empty, too long, or with a control character."""


def clean(text: str) -> str:
    """`text` as it is kept: line breaks as ``\\n``; otherwise unchanged.
    Raises `NoteError` for an empty note (only spaces and line breaks), one
    over `MAX_NOTE_CHARS` characters, or one with a control character other
    than a line break or a tab."""
    kept = text.replace("\r\n", "\n").replace("\r", "\n")
    if not kept.strip():
        raise NoteError("the note is empty (to remove a note, clear it)")
    if len(kept) > MAX_NOTE_CHARS:
        raise NoteError(
            f"the note is {len(kept)} characters long; a note keeps at most {MAX_NOTE_CHARS}"
        )
    for ch in kept:
        if ch not in _ALLOWED_CONTROLS and (ord(ch) < 0x20 or 0x7F <= ord(ch) < 0xA0):
            raise NoteError(
                f"the note holds a control character (U+{ord(ch):04X}); a note may hold "
                "text, line breaks and tabs only"
            )
        if 0xD800 <= ord(ch) <= 0xDFFF:
            raise NoteError("the note holds a broken character (a lone surrogate)")
    return kept


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class CharacterNote(_Model):
    """One character's note and when it was saved (UTC, ISO 8601)."""

    key: CharacterKey
    text: str = Field(min_length=1, max_length=MAX_NOTE_CHARS)
    saved_at: str = Field(min_length=1, max_length=40)

    @field_validator("text")
    @classmethod
    def _kept_as_saved(cls, value: str) -> str:
        # A hand-edited file holds only what `set` could have saved.
        try:
            if clean(value) != value:
                raise ValueError("a note keeps its line breaks as \\n")
        except NoteError as exc:
            raise ValueError(str(exc)) from None
        return value


class NoteFile(_Model):
    format: Literal[1] = STORE_FORMAT
    characters: list[CharacterNote] = Field(default=[], max_length=MAX_CHARACTERS)


class Stored(_Model):
    """The file as read and where it is."""

    path: str
    file: NoteFile


def default_path() -> Path:
    """``<user data dir>/wowlab/notes.json``."""
    return platformdirs.user_data_path("wowlab") / "notes.json"


def _read_bytes(path: Path) -> bytes | None:
    """The file's bytes, or None when there is none."""
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0))
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise NoteStoreError(f"{path}: {exc.strerror or exc}") from exc
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise NoteStoreError(f"{path} is not a regular file")
        if st.st_size > MAX_STORE_BYTES:
            raise NoteStoreError(f"{path} is over the {MAX_STORE_BYTES}-byte limit")
        chunks: list[bytes] = []
        total = 0
        while total <= MAX_STORE_BYTES:
            chunk = os.read(fd, MAX_STORE_BYTES + 1 - total)
            if not chunk:
                break
            chunks.append(chunk)
            total += len(chunk)
    except OSError as exc:
        raise NoteStoreError(f"{path}: {exc.strerror or exc}") from exc
    finally:
        os.close(fd)
    data = b"".join(chunks)
    if len(data) > MAX_STORE_BYTES:
        raise NoteStoreError(f"{path} is over the {MAX_STORE_BYTES}-byte limit")
    return data


def read(path: Path | None = None) -> Stored:
    """The saved notes. No file: none. Raises `NoteStoreError` for a file
    that cannot be read or is not a notes file (one entry that is not a
    note wowlab would save refuses the file: it was not written by wowlab)."""
    path = default_path() if path is None else path
    try:
        refuse_install(path.parent, "saved notes")
    except LookLocationError as exc:
        raise NoteStoreError(str(exc)) from None
    data = _read_bytes(path)
    if data is None:
        return Stored(path=str(path), file=NoteFile())
    try:
        stored = NoteFile.model_validate_json(data)
    except ValidationError as exc:
        first = exc.errors()[0]
        where = ".".join(str(p) for p in first["loc"]) or "(top level)"
        raise NoteStoreError(
            f"{path} is not a notes file ({exc.error_count()} problem(s); first at "
            f"{where}: {first['msg']})"
        ) from None
    return Stored(path=str(path), file=stored)


def note_for(file: NoteFile, key: CharacterKey) -> CharacterNote | None:
    """The note saved for one character, if any."""
    return next((n for n in file.characters if n.key == key), None)


def save(
    file: NoteFile, key: CharacterKey, text: str, *, now: datetime | None = None
) -> tuple[NoteFile, CharacterNote, CharacterNote | None]:
    """The file with `text` (`clean`ed) saved for `key`, the note saved, and
    the one it replaces, if any. Raises `NoteError` for a note wowlab does
    not keep and `NoteStoreError` past the limits."""
    kept = clean(text)
    when = (now or datetime.now(UTC)).astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    new = CharacterNote(key=key, text=kept, saved_at=when)
    old = note_for(file, key)
    if old is None and len(file.characters) >= MAX_CHARACTERS:
        raise NoteStoreError(f"wowlab keeps notes for at most {MAX_CHARACTERS} characters")
    others = [n for n in file.characters if n.key != key]
    return NoteFile(characters=[*others, new]), new, old


def clear(file: NoteFile, key: CharacterKey) -> tuple[NoteFile, CharacterNote | None]:
    """The file without `key`'s note, and the note dropped (None: there was none)."""
    old = note_for(file, key)
    return NoteFile(characters=[n for n in file.characters if n.key != key]), old


def _encoded(file: NoteFile) -> bytes:
    data = json.dumps(file.model_dump(mode="json"), indent=1, ensure_ascii=True) + "\n"
    return data.encode("ascii")


def write(file: NoteFile, path: Path | None = None) -> None:
    """Write the file whole: a temporary file beside it, renamed over it.
    The folder is refused before and after it is made when it is in an
    install. Raises `NoteStoreError`."""
    path = default_path() if path is None else path
    data = _encoded(file)
    if len(data) > MAX_STORE_BYTES:
        raise NoteStoreError(f"the saved notes would pass the {MAX_STORE_BYTES}-byte limit")
    folder = path.parent
    try:
        refuse_install(folder, "saved notes")
        make_private_dirs(folder)
        refuse_install(folder, "saved notes")
    except LookLocationError as exc:
        raise NoteStoreError(str(exc)) from None
    except OSError as exc:
        raise NoteStoreError(f"{folder}: {exc.strerror or exc}") from exc
    temporary = folder / f".{path.name}.{uuid.uuid4().hex}.tmp"
    try:
        with temporary.open("xb") as out:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        temporary.replace(path)
    except OSError as exc:
        temporary.unlink(missing_ok=True)
        raise NoteStoreError(f"{path}: {exc.strerror or exc}") from exc
