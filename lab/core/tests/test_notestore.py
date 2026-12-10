"""`notestore`: the note a player keeps for each character (M25-15).

Every case runs in `tmp_path`, with the user data directory redirected
there: the file is written whole beside itself, never inside an install.
The notes, and the edited and damaged files, are `constructed` (L8: there is
no external format here; the file is wowlab's own).
"""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from pathlib import Path

import pytest
from _user_dirs import redirect_user_dirs

from wowlab_core import notestore

KEY = notestore.CharacterKey(
    flavor="_forever_", account="LABACCOUNTA", character="1/Sandgraal-Rizzen"
)
OTHER = notestore.CharacterKey(
    flavor="_forever_", account="LABACCOUNTA", character="1/Tay-Soulrend"
)
NOW = datetime(2026, 12, 7, 12, 0, tzinfo=UTC)
# Constructed: two lines, a tab, accents, a character outside the BMP and
# markup, which is only text.
NOTE = "Farm the Ironforge cloak\n\tthen bank — Ünd 🐺 <b>x</b>"


@pytest.fixture
def data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    redirect_user_dirs(monkeypatch, tmp_path / "home")
    path = notestore.default_path()
    assert tmp_path in path.parents
    return path


def test_no_file_is_no_notes_and_creates_nothing(data: Path) -> None:
    stored = notestore.read()
    assert stored.file.characters == []
    assert notestore.note_for(stored.file, KEY) is None
    assert not data.parent.exists()


def test_a_note_round_trips_exactly_constructed(data: Path) -> None:
    file, new, old = notestore.save(notestore.NoteFile(), KEY, NOTE, now=NOW)
    assert old is None and new.text == NOTE and new.saved_at == "2026-12-07T12:00:00Z"
    notestore.write(file)
    back = notestore.read()
    assert back.file == file
    held = notestore.note_for(back.file, KEY)
    assert held is not None and held.text == NOTE
    assert notestore.note_for(back.file, OTHER) is None
    # The file is ASCII, the note's characters escaped.
    data.read_bytes().decode("ascii")
    assert json.loads(data.read_text(encoding="ascii"))["characters"][0]["text"] == NOTE


def test_a_new_note_replaces_the_old_and_others_stay() -> None:
    file, _, _ = notestore.save(notestore.NoteFile(), KEY, "one", now=NOW)
    file, _, _ = notestore.save(file, OTHER, "theirs", now=NOW)
    file, new, old = notestore.save(file, KEY, "two", now=NOW)
    assert old is not None and old.text == "one" and new.text == "two"
    assert [n.text for n in file.characters] == ["theirs", "two"]


def test_clear_drops_only_that_note() -> None:
    file, _, _ = notestore.save(notestore.NoteFile(), KEY, "one", now=NOW)
    file, _, _ = notestore.save(file, OTHER, "theirs", now=NOW)
    after, old = notestore.clear(file, KEY)
    assert old is not None and old.text == "one"
    assert [n.key for n in after.characters] == [OTHER]
    again, none = notestore.clear(after, KEY)
    assert none is None and again == after


def test_windows_line_breaks_are_kept_as_one() -> None:
    assert notestore.clean("a\r\nb\rc") == "a\nb\nc"


@pytest.mark.parametrize(
    ("text", "why"),
    [
        ("", "empty"),
        ("  \n\t ", "empty"),
        ("x" * (notestore.MAX_NOTE_CHARS + 1), "at most"),
        ("red \x1b[31m", "U+001B"),
        ("nul \x00", "U+0000"),
        ("c1 \x85", "U+0085"),
        ("del \x7f", "U+007F"),
        ("half \ud800", "surrogate"),
    ],
    ids=lambda v: f"constructed: {v!r}"[:40],
)
def test_a_note_wowlab_does_not_keep_is_refused_constructed(text: str, why: str) -> None:
    with pytest.raises(notestore.NoteError, match=re.escape(why)):
        notestore.save(notestore.NoteFile(), KEY, text, now=NOW)


def test_the_longest_note_is_kept() -> None:
    text = "y" * notestore.MAX_NOTE_CHARS
    _, new, _ = notestore.save(notestore.NoteFile(), KEY, text, now=NOW)
    assert new.text == text


@pytest.mark.parametrize(
    "content",
    [
        b"not json",
        b'{"format": 2, "characters": []}',
        b"[]",
        b'{"x": 1}',
        # An entry `set` could not have saved: a control character, a \r.
        b'{"characters": [{"key": {"flavor": "f", "account": "a", "character": "c"}, '
        b'"text": "\\u001b[31m", "saved_at": "x"}]}',
        b'{"characters": [{"key": {"flavor": "f", "account": "a", "character": "c"}, '
        b'"text": "a\\r\\nb", "saved_at": "x"}]}',
    ],
    ids=lambda v: f"constructed: {v[:30]!r}",
)
def test_a_damaged_file_is_refused_constructed(data: Path, content: bytes) -> None:
    data.parent.mkdir(parents=True)
    data.write_bytes(content)
    with pytest.raises(notestore.NoteStoreError, match="not a notes file"):
        notestore.read()


def test_a_file_over_the_limit_is_refused_unread_constructed(data: Path) -> None:
    data.parent.mkdir(parents=True)
    with data.open("wb") as out:
        out.truncate(notestore.MAX_STORE_BYTES + 1)
    with pytest.raises(notestore.NoteStoreError, match="limit"):
        notestore.read()


def test_a_folder_in_place_of_the_file_is_refused_constructed(data: Path) -> None:
    data.mkdir(parents=True)
    with pytest.raises(notestore.NoteStoreError):
        notestore.read()


def test_the_store_is_never_inside_an_install_constructed(tmp_path: Path) -> None:
    root = tmp_path / "World of Warcraft"
    (root / "_forever_").mkdir(parents=True)
    (root / ".build.info").write_bytes(b"constructed\n")
    inside = root / "_forever_" / "wowlab" / "notes.json"
    file, _, _ = notestore.save(notestore.NoteFile(), KEY, "x", now=NOW)
    with pytest.raises(notestore.NoteStoreError, match="install"):
        notestore.write(file, inside)
    with pytest.raises(notestore.NoteStoreError, match="install"):
        notestore.read(inside)
    assert not (root / "_forever_" / "wowlab").exists()


def test_a_write_leaves_no_temp_file(data: Path) -> None:
    file, _, _ = notestore.save(notestore.NoteFile(), KEY, "x", now=NOW)
    notestore.write(file)
    notestore.write(file)
    assert sorted(p.name for p in data.parent.iterdir()) == ["notes.json"]
