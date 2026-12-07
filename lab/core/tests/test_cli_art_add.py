"""`wowlab art add` (M25-04, ADR-0046; ADR-0041 (3, 4)): the player's own
picture, from a file or standard input, sniffed, stored and pinned.

The install is the owner's schema-4 capture (`macos-70450/`), set up as
`test_cli_art.py` sets it up, in `tmp_path`, with the user data directory
redirected there. The accepted pictures are the project's own originals
under `fixtures/images/` (each with its provenance row). Every refused
input is `constructed` (hostile input, L8): an SVG, an animated PNG, an
animated WebP, a header past 4096 x 4096 and a file past 6 MiB. Nothing
reads or writes a real install, and nothing goes online.
"""

from __future__ import annotations

import hashlib
import json
import os
import struct
import zlib
from pathlib import Path
from typing import Any

import pytest
from test_cli_art import _char_args, config_dir, data_dir, home, install70450, no_network
from test_ui_character_header import MAGE, WARLOCK
from typer.testing import CliRunner

from wowlab_core import art, artstore, cli, imagesniff
from wowlab_core.cli import _cmd_art

__all__ = ["config_dir", "data_dir", "home", "install70450", "no_network"]  # fixtures

runner = CliRunner()
IMAGES = Path(__file__).resolve().parent / "fixtures" / "images"
REAL = {
    "png": IMAGES / "lab-gradient-48x32.sips.png",
    "jpeg": IMAGES / "lab-gradient-48x32.sips.jpg",
    "webp": IMAGES / "lab-gradient-48x32.vp8x-alpha.webp",
    "webp-vp8": IMAGES / "lab-gradient-48x32.vp8.webp",
    "webp-vp8l": IMAGES / "lab-gradient-48x32.vp8l.webp",
}


# ─── constructed hostile pictures ────────────────────────────────────────────


def _chunk(kind: bytes, body: bytes) -> bytes:
    crc = zlib.crc32(body, zlib.crc32(kind))
    return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", crc)


def _constructed_png(width: int, height: int, extra: bytes = b"") -> bytes:
    ihdr = _chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
    idat = _chunk(b"IDAT", zlib.compress(b"\x00" * 8))
    return b"\x89PNG\r\n\x1a\n" + ihdr + extra + idat + _chunk(b"IEND", b"")


def _constructed_animated_webp() -> bytes:
    vp8x = bytes([0x02, 0, 0, 0]) + (47).to_bytes(3, "little") + (31).to_bytes(3, "little")
    body = b"WEBP" + b"VP8X" + struct.pack("<I", len(vp8x)) + vp8x
    body += b"ANIM" + struct.pack("<I", 6) + b"\x00" * 6
    return b"RIFF" + struct.pack("<I", len(body)) + body


CONSTRUCTED_SVG = (
    b'<?xml version="1.0"?><svg xmlns="http://www.w3.org/2000/svg" width="8" height="8">'
    b"<script>alert(1)</script></svg>"
)
CONSTRUCTED_APNG = _constructed_png(8, 8, _chunk(b"acTL", struct.pack(">II", 2, 0)))
CONSTRUCTED_HUGE_SIDE = _constructed_png(imagesniff.MAX_SIDE + 1, 8)


def _run(*args: str, code: int = 0, stdin: bytes | None = None) -> Any:
    done = runner.invoke(cli.app, ["art", "add", *args], input=stdin)
    assert done.exit_code == code, done.output
    return done


def _json(*args: str, stdin: bytes | None = None) -> dict[str, Any]:
    done = _run(*args, "--json", stdin=stdin)
    report: dict[str, Any] = json.loads(done.stdout)
    cli.ArtAddReport.model_validate(report)
    return report


def _store() -> artstore.ArtStore:
    return artstore.ArtStore()


# ─── accepted ────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("kind", sorted(REAL))
def test_each_accepted_kind_is_stored_as_yours_and_pinned(
    kind: str, install70450: Path, data_dir: Path, no_network: list[object]
) -> None:
    path = REAL[kind]
    data = path.read_bytes()
    report = _json(str(path), "--slot", "hero", *_char_args())
    sha = hashlib.sha256(data).hexdigest()
    entry = report["image"]["entry"]
    assert entry["sha256"] == sha
    assert entry["source"] == "player"
    assert entry["kind"] == kind.partition("-")[0]
    assert (entry["width"], entry["height"]) == (48, 32)
    assert report["added"] is True
    assert report["scope"] == art.character_scope(MAGE)
    assert report["image"]["url"] == f"/api/art/{entry['sha256']}.{path.suffix[1:]}"
    assert [p["slot"] for p in report["pins"]] == ["hero"]
    # The bytes are kept as given, under the user data directory only.
    stored = _store().read_image(sha)
    assert stored is not None and stored[1] == data
    assert (data_dir / "art" / "images").is_dir()
    assert no_network == []


def test_the_picture_is_read_from_standard_input(install70450: Path, data_dir: Path) -> None:
    data = REAL["png"].read_bytes()
    report = _json("-", "--slot", "background", *_char_args(WARLOCK), stdin=data)
    assert report["image"]["entry"]["sha256"] == hashlib.sha256(data).hexdigest()
    assert report["scope"] == art.character_scope(WARLOCK)
    assert report["slot"] == "background"


def test_without_character_the_last_played_one_is_pinned(
    install70450: Path, data_dir: Path
) -> None:
    report = _json(str(REAL["jpeg"]), "--slot", "crest")
    assert report["scope"] == art.character_scope(MAGE)  # written last


def test_the_pin_shows_first_and_art_show_resolves_it(install70450: Path, data_dir: Path) -> None:
    _json(str(REAL["png"]), "--slot", "hero", *_char_args())
    shown = json.loads(runner.invoke(cli.app, ["art", "show", *_char_args(), "--json"]).stdout)
    (row,) = shown["characters"]
    (hero,) = [s for s in row["slots"] if s["slot"] == "hero"]
    assert hero["chosen"]["source"] == "pin"
    assert hero["chosen"]["state"] == "ready"


def test_the_players_picture_shows_at_level_install_but_not_off(
    install70450: Path, data_dir: Path
) -> None:
    _json(str(REAL["png"]), "--slot", "hero", *_char_args())

    def chosen() -> str:
        shown = json.loads(runner.invoke(cli.app, ["art", "show", *_char_args(), "--json"]).stdout)
        (row,) = shown["characters"]
        return str(next(s for s in row["slots"] if s["slot"] == "hero")["chosen"]["source"])

    _store().set_level("install")
    assert chosen() == "pin"  # it came from no outside site
    _store().set_level("off")
    assert chosen() == "gradient"


def test_adding_the_same_picture_again_adds_nothing_and_moves_the_pin(
    install70450: Path, data_dir: Path
) -> None:
    first = _json(str(REAL["png"]), "--slot", "hero", *_char_args())
    again = _json(str(REAL["png"]), "--slot", "background", *_char_args())
    assert first["added"] is True and again["added"] is False
    assert len(_store().index().images) == 1
    assert sorted(p["slot"] for p in again["pins"]) == ["background", "hero"]


def test_a_second_picture_replaces_the_slots_pin(install70450: Path, data_dir: Path) -> None:
    _json(str(REAL["png"]), "--slot", "hero", *_char_args())
    second = _json(str(REAL["jpeg"]), "--slot", "hero", *_char_args())
    (pin,) = second["pins"]
    assert pin["sha256"] == second["image"]["entry"]["sha256"]


def test_text_output_says_what_was_added_and_pinned(install70450: Path, data_dir: Path) -> None:
    out = _run(str(REAL["png"]), "--slot", "hero", *_char_args()).stdout
    assert "Added your png picture, 48x32" in out
    assert f"Pinned it to hero for character:{MAGE}." in out


def test_art_list_marks_it_yours(install70450: Path, data_dir: Path) -> None:
    _json(str(REAL["png"]), "--slot", "hero", *_char_args())
    out = runner.invoke(cli.app, ["art", "list"]).stdout
    assert ", yours, added " in out
    listed = json.loads(runner.invoke(cli.app, ["art", "list", "--json"]).stdout)
    (image,) = listed["images"]
    assert image["entry"]["source"] == "player"
    assert image["pinned_for"] == [f"character:{MAGE} hero"]
    assert image["slots"] == list(art.SLOTS)  # offered for every slot


# ─── clearing and pinning ────────────────────────────────────────────────────


def test_clear_keeps_it_while_pinned_and_removes_it_with_the_pins(
    install70450: Path, data_dir: Path
) -> None:
    report = _json(str(REAL["png"]), "--slot", "hero", *_char_args())
    sha = report["image"]["entry"]["sha256"]
    kept = json.loads(runner.invoke(cli.app, ["art", "clear", "--json"]).stdout)
    assert kept["result"]["kept"] == [sha]
    assert _store().entry(sha) is not None
    gone = json.loads(runner.invoke(cli.app, ["art", "clear", "--pins", "--json"]).stdout)
    assert gone["result"]["removed"] == [sha]
    assert _store().entry(sha) is None


def test_it_can_be_unpinned_and_pinned_as_any_stored_image(
    install70450: Path, data_dir: Path
) -> None:
    sha = _json(str(REAL["png"]), "--slot", "hero", *_char_args())["image"]["entry"]["sha256"]
    done = runner.invoke(cli.app, ["art", "unpin", *_char_args(), "--json"])
    assert done.exit_code == 0, done.output
    assert json.loads(done.stdout)["pins"] == []
    done = runner.invoke(
        cli.app, ["art", "pin", sha, "--slot", "crest", "--faction", "horde", "--json"]
    )
    assert done.exit_code == 0, done.output
    assert json.loads(done.stdout)["pins"][0]["sha256"] == sha


def test_the_picture_is_kept_past_the_cap_while_it_is_being_pinned(tmp_path: Path) -> None:
    """`put_pinned` spares the new picture from the eviction it runs, so a
    full store cannot evict it before its pin protects it (constructed
    cap)."""
    data = REAL["png"].read_bytes()
    found = imagesniff.sniff(data)
    assert isinstance(found, imagesniff.Sniffed)
    store = artstore.ArtStore(tmp_path / "art", cap_bytes=1)
    stored, kept = store.put_pinned(data, found, scope="character:R/C", slot="hero")
    assert stored.evicted == [] and stored.added is True
    assert kept.pins[0].sha256 == stored.entry.sha256
    assert store.entry(stored.entry.sha256) is not None


# ─── refused ─────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("data", "words"),
    [
        pytest.param(CONSTRUCTED_SVG, "SVG picture is not taken", id="constructed-svg"),
        pytest.param(CONSTRUCTED_APNG, "animated PNG is not taken", id="constructed-apng"),
        pytest.param(
            _constructed_animated_webp(), "animated WebP is not taken", id="constructed-anim-webp"
        ),
        pytest.param(
            CONSTRUCTED_HUGE_SIDE, "larger than 4096 x 4096 pixels", id="constructed-too-wide"
        ),
        pytest.param(b"GIF89a" + b"\x00" * 32, "not a picture wowlab takes", id="constructed-gif"),
        pytest.param(b"", "the picture is empty", id="constructed-empty"),
    ],
)
def test_constructed_refusals_store_nothing(
    data: bytes, words: str, install70450: Path, data_dir: Path, tmp_path: Path
) -> None:
    path = tmp_path / "picture.bin"
    path.write_bytes(data)
    done = _run(str(path), "--slot", "hero", *_char_args(), code=1)
    assert words in done.output
    assert not (data_dir / "art").exists()


def test_constructed_file_past_six_mib_is_refused_before_it_is_sniffed(
    install70450: Path, data_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = REAL["png"].read_bytes()
    path = tmp_path / "big.png"
    path.write_bytes(real + b"\x00" * (_cmd_art.ART_ADD_MAX_BYTES + 1 - len(real)))
    sniffed: list[int] = []
    monkeypatch.setattr(imagesniff, "sniff", lambda data: sniffed.append(len(data)))
    done = _run(str(path), "--slot", "hero", *_char_args(), code=1)
    assert "larger than the 6 MiB wowlab takes" in done.output
    assert sniffed == []
    assert not (data_dir / "art").exists()


def test_constructed_standard_input_past_six_mib_is_refused(
    install70450: Path, data_dir: Path
) -> None:
    data = b"\x89PNG\r\n\x1a\n" + b"\x00" * _cmd_art.ART_ADD_MAX_BYTES
    done = _run("-", "--slot", "hero", *_char_args(), code=1, stdin=data)
    assert "larger than the 6 MiB" in done.output
    assert not (data_dir / "art").exists()


def test_exactly_six_mib_is_read_whole(tmp_path: Path) -> None:
    """The cap is inclusive: a file of exactly 6 MiB reaches the sniffer
    (constructed: trailing filler, so the sniffer refuses it for that)."""
    path = tmp_path / "six.png"
    real = REAL["png"].read_bytes()
    path.write_bytes(real + b"\x00" * (_cmd_art.ART_ADD_MAX_BYTES - len(real)))
    assert len(_cmd_art._art_add_bytes(str(path))) == _cmd_art.ART_ADD_MAX_BYTES


def test_a_folder_is_refused(install70450: Path, data_dir: Path, tmp_path: Path) -> None:
    done = _run(str(tmp_path), "--slot", "hero", *_char_args(), code=1)
    assert "is not a file" in done.output or "cannot read" in done.output
    assert not (data_dir / "art").exists()


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="no named pipes here")
def test_a_named_pipe_is_refused_without_waiting_for_a_writer(
    install70450: Path, data_dir: Path, tmp_path: Path
) -> None:
    pipe = tmp_path / "pipe.png"
    os.mkfifo(pipe)
    done = _run(str(pipe), "--slot", "hero", *_char_args(), code=1)
    assert "is not a file" in done.output
    assert not (data_dir / "art").exists()


def test_a_missing_file_is_refused(install70450: Path, data_dir: Path, tmp_path: Path) -> None:
    done = _run(str(tmp_path / "nope.png"), "--slot", "hero", *_char_args(), code=1)
    assert "cannot read" in done.output
    assert not (data_dir / "art").exists()


def test_an_unknown_slot_is_a_usage_error(install70450: Path, data_dir: Path) -> None:
    done = _run(str(REAL["png"]), "--slot", "race_icon", *_char_args(), code=2)
    assert "is not an art slot" in done.output


def test_an_unknown_character_stores_nothing(install70450: Path, data_dir: Path) -> None:
    done = runner.invoke(
        cli.app, ["art", "add", str(REAL["png"]), "--slot", "hero", "--character", "Nobody"]
    )
    assert done.exit_code != 0
    assert not (data_dir / "art" / "images").exists() or not any(
        (data_dir / "art" / "images").iterdir()
    )


def test_nothing_in_the_install_changes(install70450: Path, data_dir: Path) -> None:
    def tree() -> dict[str, tuple[int, int]]:
        return {
            str(p.relative_to(install70450)): (p.stat().st_size, p.stat().st_mtime_ns)
            for p in sorted(install70450.rglob("*"))
        }

    before = tree()
    _json(str(REAL["png"]), "--slot", "hero", *_char_args())
    assert tree() == before


def test_a_store_inside_an_install_is_refused(install70450: Path, tmp_path: Path) -> None:
    data = REAL["png"].read_bytes()
    found = imagesniff.sniff(data)
    assert isinstance(found, imagesniff.Sniffed)
    store = artstore.ArtStore(install70450 / "art")
    with pytest.raises(artstore.ArtStoreError):
        store.put_pinned(data, found, scope="character:R/C", slot="hero")
    assert not (install70450 / "art").exists()
