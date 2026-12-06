"""artsgdb: pictures of the game from SteamGridDB, with the player's own key (M23-06).

ADR-0041 (2, 3, 5). SteamGridDB's API v2 lists the pictures people made for
a game: heroes (wide banners), grids, logos and icons. It has no race or
class tags, so this module only lists a game's pictures, keeps the lists,
and downloads the ones `wowlab art fill` asks for into the art store; which
picture goes where is `wowlab_core.art`'s.

**The key.** The player creates a key at SteamGridDB and keeps it with
`wowlab art key set` (asked for, hidden; the UI refuses the command). It is
kept in `<user config>/wowlab/steamgriddb-key/key.json`, mode 0600, in a
folder made 0700 that holds nothing else, never in an install, never in
argv, a log or `doctor`. `ApiKey` hides it from `repr` and cannot be pickled
or copied. Nothing here logs.

Up to M24-05 the key was kept in `<user config>/wowlab/steamgriddb/`, which
on macOS and Windows is the same folder as the kept lists (`cache_dir()`:
platformdirs gives one folder for config and data there), so clearing the
lists by hand lost the key. Every key operation first moves a key found
there into the key's own folder (`move_old_key`): renamed, never read or
copied, so its mode is kept; refused into an install or through a link;
once moved there is nothing left to move.

**What is asked, and of whom.** Two hosts, https only, through the shared
fetcher (`httpsget`): the API at `www.steamgriddb.com`, which alone gets the
key (a `PrivateHeader` bound to that host, dropped on any redirect), and the
images at `cdn2.steamgriddb.com`, which never gets it. Both get the
ordinary header `User-Agent: wowlab/<version>` (`USER_AGENT`); SteamGridDB's
front refuses urllib's own with a 403, which is told apart from a 401 (the
key not accepted). SteamGridDB learns
the player's address, the key, a game's name and id; never a character or
anything read from an install.

- The game is found by name (`/search/autocomplete/{term}`) and its id is
  kept for good. World of Warcraft is 33707 on 2026-11-30, but no game id is
  named here: it is what the search answers. Forever has no game of its
  own at SteamGridDB (on 2026-11-30 a search for "World of Warcraft
  Forever" answered byte for byte what a search for "World of Warcraft"
  did, `fixtures/steamgriddb/`), so every client is searched for as World
  of Warcraft (`SEARCH_TERM`).
- A list (`/{heroes,grids,logos,icons}/game/{id}`) asks for still pictures
  only, with nsfw, humor and epilepsy off, as PNG, JPEG or WebP (the ones
  of those the list's kind can have), and is kept for 30 days. A JSON
  answer is read up to 1 MiB. SteamGridDB answers a list 50 items a page
  (`limit`, with `total` counting every page). Each page is kept on its
  own. A fill reads page 0 for the game's top picture, and the pages after
  it (`SgdbClient.find`) only for a pick that is not on page 0, so a pick
  that slides off the first page is not reported gone. A fill looks for a
  pick on the first `PICK_PAGES` pages only (M25-30): each page is one of
  the fill's 12 requests, so a pick further down would spend most of them,
  and SteamGridDB's API v2 documents no way to ask for one picture by its
  id. A pick not found there, on a list that goes on, is reported as not
  looked for further, never as gone. A pin (a picture the player chose in
  the picker, which shows every page wowlab reads) is looked for on all
  `MAX_LIST_PAGES`, within the same budget. The packaged picks' check
  (`test_artsgdb`) refuses a pick that is not on its list's recorded
  first page.
- An image address from a list must be `https://cdn2.steamgriddb.com/` and
  a plain path: no port, no user name, no query, no fragment, no `..`
  (`check_image_url`); a list item whose address is not is dropped. An image
  is read up to 6 MiB (cut by the fetcher, before the sniffer sees a byte),
  within a total time (`DOWNLOAD_DEADLINE_S`) as well as the per-read
  timeout, then passed through `imagesniff.sniff` and kept in `artstore`
  under `art.sgdb_asset_id`. A small slot (an icon or a crest) takes the
  list's `thumb`, stored as a thumbnail (`ImageEntry.thumb`), which the
  resolver never shows in a large slot. A picture that is refused (too
  large, not a still image, an address or status wowlab does not take) is
  kept as failed for a day (`failed.json`), and not asked for again until
  then.
- No redirect is followed, from either host, a same-host one included
  (`httpsget.fetch(..., follow_redirects=False)`, M22-32): a 3xx is refused
  and nothing is fetched from the address it names, so one budget slot is
  one request.
- One fill (`SgdbFiller`, one per `art fill` run) makes at most
  `MAX_REQUESTS` requests, one at a time, at least `MIN_INTERVAL_S` apart
  (`Budget`). Separate processes share `requests.lock`, so two fills at
  once are serialized and spaced too. The searches and lists kept on disk
  cost nothing.
- Browsing (`browse`, `art fill --choices`, M23-17; ADR-0041's amendment
  of 2026-11-30): the art picker's click fetches the small copies of one
  slot's pictures, `BROWSE_PAGE` at a time (the picker's "More" asks for
  the next), within a budget of its own, `BROWSE_MAX_REQUESTS` requests
  (the lists it reads included), on the same lock and spacing. Each is
  stored as a thumbnail (`ImageEntry.thumb`) under its `asset_id`, so it
  never shows in a large slot; a picture with no small copy is fetched
  full size. Nothing is fetched without a key.

What is kept of a list item: its id, score, style, size, type, addresses
and the author's name. The author's Steam id and avatar are not read.

**Offline.** `SgdbGameSource` answers `art show` and `art choices` from the
kept lists alone: it needs no key and asks nothing.
"""

from __future__ import annotations

import errno
import json
import os
import re
import stat
import sys
import threading
import time
import unicodedata
import urllib.parse
import uuid
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal, override

import platformdirs
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from wowlab_core import __version__, art, httpsget, imagesniff
from wowlab_core.artstore import ArtStore, ArtStoreError, ImageEntry, Slot
from wowlab_core.errors import WowlabError
from wowlab_core.lookstore import LookLocationError, refuse_install
from wowlab_core.snapshot import make_private_dirs

__all__ = [
    "API_HOST",
    "API_PAGE_SIZE",
    "API_ROOT",
    "BROWSE_MAX_REQUESTS",
    "BROWSE_PAGE",
    "CDN_HOST",
    "DOWNLOAD_DEADLINE_S",
    "LIST_TTL",
    "MAX_BROWSE_PAGES",
    "MAX_IMAGE_BYTES",
    "MAX_JSON_BYTES",
    "MAX_LIST_PAGES",
    "MAX_REQUESTS",
    "MIN_INTERVAL_S",
    "PICK_PAGES",
    "SEARCH_TERM",
    "SMALL_SLOTS",
    "USER_AGENT",
    "ApiKey",
    "AssetList",
    "BrowseItem",
    "BrowseResult",
    "BrowseState",
    "Budget",
    "BudgetSpentError",
    "GameHit",
    "KeyMove",
    "ListPage",
    "SgdbAsset",
    "SgdbCache",
    "SgdbClient",
    "SgdbError",
    "SgdbFiller",
    "SgdbGameSource",
    "SgdbImageError",
    "SgdbKeyError",
    "SgdbKeyExposedError",
    "SgdbReplyError",
    "browse",
    "cache_dir",
    "check_image_url",
    "config_dir",
    "has_key",
    "key_path",
    "list_url",
    "move_old_key",
    "move_old_key_action",
    "old_key_dir",
    "parse_assets",
    "parse_page",
    "parse_search",
    "read_key",
    "remove_key",
    "save_key",
    "search_url",
]

API_HOST = "www.steamgriddb.com"
CDN_HOST = "cdn2.steamgriddb.com"
API_ROOT = f"https://{API_HOST}/api/v2"
SEARCH_TERM = "World of Warcraft"
# Sent on every request, to the API and the CDN alike: SteamGridDB's front
# answers urllib's own `Python-urllib/3.x` with a 403 (seen 2026-11-30).
USER_AGENT = f"wowlab/{__version__}"

MAX_JSON_BYTES = 1024 * 1024  # ADR-0041 (3)
MAX_IMAGE_BYTES = 6 * 1024 * 1024  # ADR-0041 (3); the store takes up to 32 MiB
MAX_REQUESTS = 12  # per fill, ADR-0041 (2)
BROWSE_MAX_REQUESTS = 20  # per art-picker click, ADR-0041's amendment of 2026-11-30
BROWSE_PAGE = 20  # pictures per browse page: the picker's first view, then each "More"
MIN_INTERVAL_S = 1.0  # between the starts of two requests
REQUEST_TIMEOUT_S = 15.0  # per read
API_DEADLINE_S = 20.0  # a whole JSON answer
DOWNLOAD_DEADLINE_S = 30.0  # a whole image
LIST_TTL = timedelta(days=30)
MAX_LIST_ITEMS = 500
API_PAGE_SIZE = 50  # SteamGridDB's `limit` (seen 2026-11-30); a reply's own wins
MAX_LIST_PAGES = MAX_LIST_ITEMS // API_PAGE_SIZE  # pages 0 to 9 of a list, no further
PICK_PAGES = 5  # a fill looks for a pick on pages 0 to 4 of its list, no further (M25-30)

SMALL_SLOTS: frozenset[Slot] = art.THUMB_SLOTS
"""Slots shown small, which take a list item's `thumb`, stored apart from
the full-size picture (`ImageEntry.thumb`)."""
FAILED_TTL = timedelta(hours=24)
MAX_FAILED = 500

# The list each picture kind comes from, and the image types it is asked for:
# PNG, JPEG and WebP, less what SteamGridDB says that kind cannot be
# (a logo is PNG or WebP, an icon PNG; [verify] by the owner's live test).
_PATHS: Mapping[art.AssetType, str] = {
    "hero": "heroes",
    "grid": "grids",
    "logo": "logos",
    "icon": "icons",
}
_MIMES: Mapping[art.AssetType, tuple[str, ...]] = {
    "hero": ("image/png", "image/jpeg", "image/webp"),
    "grid": ("image/png", "image/jpeg", "image/webp"),
    "logo": ("image/png", "image/webp"),
    "icon": ("image/png",),
}
_ALLOWED_MIMES = frozenset({"image/png", "image/jpeg", "image/webp"})

# Which kinds a slot is filled from, in the order its top picture is sought.
_SLOT_ORDER: Mapping[Slot, tuple[art.AssetType, ...]] = {
    "background": ("hero", "grid"),
    "hero": ("hero", "grid"),
    "logo": ("logo",),
    "crest": ("logo", "icon"),
    "class_icon": ("icon",),
    "spec_icon": ("icon",),
}

_FOLDER = "steamgriddb"
# The key's own folder (M24-05): it holds the key and nothing else.
_KEY_FOLDER = "steamgriddb-key"
_KEY_FILE = "key.json"
_GAMES_FILE = "games.json"
_LISTS = "lists"
_FAILED_FILE = "failed.json"
_LOCK_FILE = "requests.lock"
_MAX_FILE_BYTES = 4 * 1024 * 1024
_O_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
_O_BINARY = getattr(os, "O_BINARY", 0)
_O_NONBLOCK = getattr(os, "O_NONBLOCK", 0)

# A SteamGridDB key: letters and digits (theirs are 32 hex digits); anything
# else (a space, a quote, a line break) is refused before it is kept.
_KEY = re.compile(r"[A-Za-z0-9_-]{16,128}")
# An image address: the CDN host, then a plain path.
_IMAGE_URL = re.compile(r"https://cdn2\.steamgriddb\.com/[A-Za-z0-9_./-]{1,512}")


# ─── errors ──────────────────────────────────────────────────────────────────


class SgdbError(WowlabError):
    """Something SteamGridDB, or wowlab's own SteamGridDB files, did not give."""


class SgdbKeyError(SgdbError):
    """The key could not be kept, read or used."""


class SgdbKeyExposedError(SgdbKeyError):
    """The key's file can be read by other users of this computer (POSIX),
    so it is not used. `doctor` tells this apart from a damaged file."""


class SgdbReplyError(SgdbError):
    """An answer that is not what the API v2 sends."""


class BudgetSpentError(SgdbError):
    """The fill has made as many requests as it may."""


class SgdbImageError(SgdbReplyError):
    """A picture SteamGridDB's image server would not give, or that wowlab
    refused (too large, not a still PNG, JPEG or WebP): kept as failed for a
    day, so the next fill does not ask for it again."""


# ─── where things are ────────────────────────────────────────────────────────


def config_dir() -> Path:
    """`<user config dir>/wowlab/steamgriddb-key`, read at call time: the
    key's folder, which holds the key and nothing else (M24-05)."""
    return platformdirs.user_config_path("wowlab") / _KEY_FOLDER


def old_key_dir() -> Path:
    """`<user config dir>/wowlab/steamgriddb`, read at call time: where the
    key was kept before M24-05. On macOS and Windows it is `cache_dir()`."""
    return platformdirs.user_config_path("wowlab") / _FOLDER


def key_path() -> Path:
    """The file that holds the key."""
    return config_dir() / _KEY_FILE


def cache_dir() -> Path:
    """`<user data dir>/wowlab/steamgriddb`, read at call time: the kept
    searches and lists."""
    return platformdirs.user_data_path("wowlab") / _FOLDER


def _refuse_place(folder: Path, what: str) -> None:
    try:
        refuse_install(folder, what)
    except LookLocationError as exc:
        raise SgdbError(f"refused: {exc}; nothing was written or removed") from None
    if folder.is_symlink():
        raise SgdbError(f"{folder} is a link; wowlab writes only into a real folder")


def _private_folder(folder: Path, what: str, *, outside: bool) -> None:
    """Make `folder` (0700), refused in a game install or through a link;
    on POSIX one already there is made 0700 too (it may predate wowlab's
    rules, or have been widened)."""
    _refuse_place(folder, what)
    make_private_dirs(folder, outside=outside)
    _refuse_place(folder, what)
    if not folder.is_dir():
        raise SgdbError(f"{folder} is not a folder wowlab made")
    if os.name == "posix" and stat.S_IMODE(folder.stat().st_mode) != 0o700:
        folder.chmod(0o700)


def _write_private(path: Path, data: bytes, what: str, *, outside: bool) -> None:
    """`data` into `path`, whole, 0600, through a new temporary file beside
    it (`O_EXCL`, no link followed) moved into place; the folder made 0700
    (`outside`: even when it is not under the user data directory). Refused,
    nothing written, in a game install or through a link."""
    folder = path.parent
    _private_folder(folder, what, outside=outside)
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise SgdbError(f"{path} is not a plain file; nothing was written")
    tmp = folder / f".{path.name}.{uuid.uuid4().hex}.tmp"
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _O_NOFOLLOW | _O_BINARY, 0o600)
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def _read_private(path: Path, *, owner_only: bool) -> bytes | None:
    """The bytes of `path`, None when there is none. Opened without
    following a link or waiting; a file that is not a regular one, too
    large, or (with `owner_only`, on POSIX) readable by others is refused."""
    try:
        fd = os.open(path, os.O_RDONLY | _O_NOFOLLOW | _O_BINARY | _O_NONBLOCK)
    except FileNotFoundError:
        return None
    except OSError as exc:
        why = f" ({exc.strerror})" if exc.strerror else ""
        raise SgdbError(f"{path} could not be read{why}") from None
    with os.fdopen(fd, "rb") as handle:
        st = os.fstat(handle.fileno())
        if not stat.S_ISREG(st.st_mode):
            raise SgdbError(f"{path} is not a plain file; it was not read")
        if st.st_size > _MAX_FILE_BYTES:
            raise SgdbError(f"{path} is larger than wowlab reads; it was not read")
        if owner_only and os.name == "posix" and st.st_mode & 0o077:
            raise SgdbKeyExposedError(
                f"{path} can be read by other users of this computer, so wowlab does not use "
                "it; run `wowlab art key set` again to keep the key readable by you only"
            )
        return handle.read(_MAX_FILE_BYTES + 1)[:_MAX_FILE_BYTES]


# ─── the key ─────────────────────────────────────────────────────────────────


class ApiKey:
    """A SteamGridDB key. `repr` and `str` never show it; `value()` is the
    one way to read it. It cannot be pickled or copied."""

    __slots__ = ("_value",)

    def __init__(self, value: str) -> None:
        if not _KEY.fullmatch(value):
            raise SgdbKeyError(
                "a SteamGridDB key is 16 to 128 letters, digits, '-' or '_', as your "
                "SteamGridDB preferences page shows it; that is not one"
            )
        self._value = value

    def value(self) -> str:
        return self._value

    def header(self) -> httpsget.PrivateHeader:
        """The `Authorization` header, bound to the API host."""
        return httpsget.PrivateHeader(API_HOST, "Authorization", f"Bearer {self._value}")

    @override
    def __repr__(self) -> str:
        return "ApiKey(<hidden>)"

    @override
    def __str__(self) -> str:
        return self.__repr__()

    @override
    def __reduce_ex__(self, protocol: Any) -> Any:
        raise TypeError("a SteamGridDB key is never pickled or copied")


_KEY_WHAT = "the SteamGridDB key"


# What `move_old_key_action` did (M25-29): moved the old key into the key's
# own folder, or removed an old copy because the key's folder already held a
# key (that key is the one kept). Nothing done is None.
KeyMove = Literal["moved", "old_copy_removed"]
# What `_move_old` did, with the case where another wowlab moved the key
# between the checks and the move, which this process did not do.
_Moved = Literal["moved", "old_copy_removed", "moved_by_another", "nothing"]


def move_old_key() -> Path | None:
    """Move a key kept in `old_key_dir()` (where it was kept before M24-05)
    into the key's own folder, `config_dir()`; return where it now is, or
    None when there was nothing to move. Every key operation runs it first,
    so the move happens once and each later run finds nothing to move.

    The file is renamed, never read or copied, so its mode goes with it (a
    key `save_key` kept is 0600; one other users can read stays refused by
    `read_key`); the key's folder is made 0700. Refused, nothing moved, when
    either folder is in a game install or is a link, or the old file is not
    a plain file. When the key's folder already holds a key, that key is the
    one kept and the old file is removed (a leftover copy beside the lists
    would come back after `remove_key`)."""
    done = _move_old()
    path = key_path()
    if done == "moved":
        return path
    if done == "moved_by_another" and path.is_file() and not path.is_symlink():
        return path
    return None


def move_old_key_action() -> KeyMove | None:
    """`move_old_key`, saying what this call did (M25-29): `moved`, the old
    key renamed into the key's own folder; `old_copy_removed`, an old copy
    removed because the key's folder already held a key, the one kept; None
    when it did nothing, also when another wowlab moved the key meanwhile.
    Raises as `move_old_key` does."""
    done = _move_old()
    if done == "moved" or done == "old_copy_removed":
        return done
    return None


def _move_old() -> _Moved:
    """The move `move_old_key` describes, and what it did."""
    old_folder = old_key_dir()
    old = old_folder / _KEY_FILE
    if not (old_folder.exists() or old_folder.is_symlink()) or not os.path.lexists(old):
        return "nothing"
    _refuse_place(old_folder, _KEY_WHAT)
    if old.is_symlink() or not old.is_file():
        raise SgdbKeyError(f"{old} is not a plain file; it was not moved")
    path = key_path()
    _private_folder(path.parent, _KEY_WHAT, outside=True)
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise SgdbKeyError(f"{path} is not a plain file; the key in {old} was not moved")
    if path.exists():
        old.unlink(missing_ok=True)
        return "old_copy_removed"
    try:
        _move_no_clobber(old, path)
    except FileExistsError:
        # Another wowlab kept a key meanwhile: that newer key is the one kept.
        old.unlink(missing_ok=True)
        return "old_copy_removed"
    except FileNotFoundError:
        # Another wowlab moved it meanwhile.
        return "moved_by_another"
    except OSError as exc:
        why = f" ({exc.strerror})" if exc.strerror else ""
        raise SgdbKeyError(
            f"{old} could not be moved to {path.parent}{why}; it was left where it is"
        ) from None
    return "moved"


# Where a file system has no hard links (or no more of them), the move
# falls back to a rename.
_NO_HARD_LINK = frozenset({errno.EPERM, errno.ENOTSUP, errno.EMLINK})


def _move_no_clobber(old: Path, new: Path) -> None:
    """Move `old` to `new` without ever replacing a `new` that is there:
    on POSIX a hard link (which refuses an existing `new`), then the old name
    removed; a file system without hard links gets a rename instead. On
    Windows a rename, which refuses an existing `new` itself. Raises
    `FileExistsError` when `new` is there, `FileNotFoundError` when `old`
    is gone."""
    if os.name != "posix":
        old.rename(new)
        return
    try:
        os.link(old, new, follow_symlinks=False)  # linkat(2): a link is not followed
    except OSError as exc:
        if exc.errno not in _NO_HARD_LINK:
            raise
        old.rename(new)
        return
    old.unlink()


def save_key(key: ApiKey) -> Path:
    """Keep the key in `key_path()` (0600, its folder 0700), replacing what
    was there; return the path."""
    move_old_key()
    path = key_path()
    body = (json.dumps({"api_key": key.value()}) + "\n").encode("ascii")
    _write_private(path, body, _KEY_WHAT, outside=True)
    return path


def read_key() -> ApiKey | None:
    """The kept key, or None when none is kept. A file that is not one, or
    that other users can read, raises `SgdbKeyError` and never quotes it."""
    move_old_key()
    path = key_path()
    folder = path.parent
    if not (folder.exists() or folder.is_symlink()):
        return None
    _refuse_place(folder, _KEY_WHAT)
    data = _read_private(path, owner_only=True)
    if data is None:
        return None
    try:
        value = json.loads(data.decode("utf-8"))["api_key"]
        if not isinstance(value, str):
            raise TypeError
        return ApiKey(value)
    except (ValueError, KeyError, TypeError, UnicodeDecodeError, SgdbKeyError):
        raise SgdbKeyError(
            f"{path} does not hold a key wowlab can use; run `wowlab art key set` again"
        ) from None


def has_key() -> bool:
    """Whether a key is kept (a file is there; it is not read). A key that
    could not be moved from the old folder is not one."""
    try:
        move_old_key()
    except (SgdbError, OSError):
        return False
    path = key_path()
    return path.is_file() and not path.is_symlink()


def remove_key() -> bool:
    """Remove the kept key; whether there was one. Refused, nothing removed,
    in a game install, through a link, or when the file is not a regular one.
    A key still in the old folder is moved first, so it is the one removed."""
    move_old_key()
    path = key_path()
    folder = path.parent
    if not (folder.exists() or folder.is_symlink()):
        return False
    _refuse_place(folder, _KEY_WHAT)
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise SgdbKeyError(f"{path} is not a plain file; it was left alone")
    try:
        path.unlink()
    except FileNotFoundError:
        return False
    return True


# ─── addresses ───────────────────────────────────────────────────────────────


def check_image_url(url: str) -> str:
    """`url` if it is an image address wowlab fetches: `https://`, the CDN
    host exactly (no port, no user name, no upper case, no trailing dot),
    then a plain path of letters, digits, `_`, `-`, `.` and `/`, with no
    empty or `..` segment, no query and no fragment. Raises
    `httpsget.HttpsRefusedError` otherwise; nothing is fetched."""
    refused = httpsget.HttpsRefusedError(
        "that picture's address is not one wowlab fetches; nothing was fetched from it"
    )
    if not isinstance(url, str) or not _IMAGE_URL.fullmatch(url):
        raise refused
    path = url[len(f"https://{CDN_HOST}") :]
    segments = path.split("/")[1:]
    if any(s in ("", ".", "..") for s in segments):
        raise refused
    parts = urllib.parse.urlsplit(url)
    if (
        parts.scheme != "https"
        or parts.netloc != CDN_HOST
        or parts.query
        or parts.fragment
        or parts.path != path
    ):
        raise refused
    httpsget.check_url(url, {CDN_HOST})
    return url


def search_url(term: str) -> str:
    return f"{API_ROOT}/search/autocomplete/{urllib.parse.quote(term, safe='')}"


def list_url(game_id: int, asset_type: art.AssetType, page: int = 0) -> str:
    """The address of one page of a list. Page 0 is asked for without a
    `page` field, as it always was; pages 0 to `MAX_LIST_PAGES` - 1 only."""
    page = int(page)
    if not 0 <= page < MAX_LIST_PAGES:
        raise SgdbError(f"wowlab reads pages 0 to {MAX_LIST_PAGES - 1} of a list, not {page}")
    fields = {
        "types": "static",
        "nsfw": "false",
        "humor": "false",
        "epilepsy": "false",
        "mimes": ",".join(_MIMES[asset_type]),
    }
    if page:
        fields["page"] = str(page)
    query = urllib.parse.urlencode(fields)
    return f"{API_ROOT}/{_PATHS[asset_type]}/game/{int(game_id)}?{query}"


# ─── reading the answers ─────────────────────────────────────────────────────


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


_ID = Field(ge=1, le=(1 << 31) - 1)


class GameHit(_Model):
    """One game a search found."""

    id: int = _ID
    name: str = Field(min_length=1, max_length=200)


class SgdbAsset(_Model):
    """One picture of a list, as kept. ``url`` and ``thumb`` passed
    `check_image_url`; ``author`` is the author's name only."""

    asset_type: art.AssetType
    id: int = _ID
    score: int = 0
    style: str | None = Field(default=None, max_length=40)
    width: int | None = Field(default=None, ge=1, le=1 << 16)
    height: int | None = Field(default=None, ge=1, le=1 << 16)
    mime: str
    url: str
    thumb: str | None = None
    author: str | None = Field(default=None, min_length=1, max_length=100)

    @property
    def store_id(self) -> str:
        return art.sgdb_asset_id(self.asset_type, self.id)


def _reply(body: bytes) -> dict[str, Any]:
    """An API v2 answer whose `success` is true and whose `data` is a list."""
    try:
        reply = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise SgdbReplyError("SteamGridDB's answer is not JSON") from None
    if not isinstance(reply, dict) or reply.get("success") is not True:
        raise SgdbReplyError("SteamGridDB's answer does not say it succeeded")
    if not isinstance(reply.get("data"), list):
        raise SgdbReplyError("SteamGridDB's answer has no list of results")
    return reply


def _data(body: bytes) -> list[Any]:
    """The `data` list of an API v2 answer whose `success` is true."""
    data: list[Any] = _reply(body)["data"]
    return data


def _whole(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def parse_search(body: bytes) -> list[GameHit]:
    """The games of a `/search/autocomplete` answer; an item that is not
    one (no whole-number id, no name) is left out."""
    hits: list[GameHit] = []
    for item in _data(body)[:MAX_LIST_ITEMS]:
        if not isinstance(item, dict):
            continue
        try:
            hits.append(
                GameHit.model_validate(
                    {"id": _whole(item.get("id")) or 0, "name": item.get("name")}
                )
            )
        except ValidationError:
            continue
    return hits


def _author_name(author: object) -> str | None:
    """The author's name, printable, at most 100 characters; the rest of
    the author (Steam id, avatar) is not read."""
    if not isinstance(author, dict):
        return None
    name = author.get("name")
    if not isinstance(name, str):
        return None
    shown = "".join(ch for ch in name if unicodedata.category(ch)[0] != "C").strip()
    return shown[:100] or None


def _image_or_none(url: object) -> str | None:
    if not isinstance(url, str):
        return None
    try:
        return check_image_url(url)
    except httpsget.HttpsRefusedError:
        return None


def parse_assets(body: bytes, asset_type: art.AssetType) -> list[SgdbAsset]:
    """The pictures of a list answer, in its order. An item is left out
    when its id is not a whole number, its address fails
    `check_image_url`, its type is not PNG, JPEG or WebP, or it says it is
    nsfw, humor or epilepsy; a `thumb` that fails the check is dropped and
    the item kept."""
    return _assets_of(_data(body), asset_type)


class ListPage(_Model):
    """One page of a list answer: its pictures (`parse_assets`'s), the
    whole list's `total` when the answer says it, and whether a page after
    this one is there to read (`more`)."""

    page: int = Field(ge=0, lt=MAX_LIST_PAGES)
    assets: list[SgdbAsset]
    total: int | None = Field(default=None, ge=0)
    more: bool = False


def parse_page(body: bytes, asset_type: art.AssetType, page: int) -> ListPage:
    """Page ``page`` of a list answer. There is ``more`` when the answer's
    `total` counts items past this page (its `limit`, else
    `API_PAGE_SIZE`, a page), or, with no `total`, when the page is full;
    never past page `MAX_LIST_PAGES` - 1."""
    reply = _reply(body)
    data: list[Any] = reply["data"]
    total = _whole(reply.get("total"))
    limit = _whole(reply.get("limit"))
    size = limit if limit is not None and limit > 0 else API_PAGE_SIZE
    if total is not None and total >= 0:
        more = (page + 1) * size < total
    else:
        total = None
        more = len(data) >= size
    return ListPage(
        page=page,
        assets=_assets_of(data, asset_type),
        total=total,
        more=more and page + 1 < MAX_LIST_PAGES,
    )


def _assets_of(data: list[Any], asset_type: art.AssetType) -> list[SgdbAsset]:
    out: list[SgdbAsset] = []
    for item in data[:MAX_LIST_ITEMS]:
        if not isinstance(item, dict):
            continue
        if any(
            item.get(flag) is not False for flag in ("nsfw", "humor", "epilepsy") if flag in item
        ):
            continue
        url = _image_or_none(item.get("url"))
        mime = item.get("mime")
        if url is None or mime not in _ALLOWED_MIMES:
            continue
        style = item.get("style")
        try:
            out.append(
                SgdbAsset(
                    asset_type=asset_type,
                    id=_whole(item.get("id")) or 0,
                    score=_whole(item.get("score")) or 0,
                    style=style if isinstance(style, str) and len(style) <= 40 else None,
                    width=_whole(item.get("width")) or None,
                    height=_whole(item.get("height")) or None,
                    mime=str(mime),
                    url=url,
                    thumb=_image_or_none(item.get("thumb")),
                    author=_author_name(item.get("author")),
                )
            )
        except ValidationError:
            continue
    return out


# ─── what is kept on disk ────────────────────────────────────────────────────


class _Games(_Model):
    format: Literal[1] = 1
    games: dict[str, GameHit] = {}


class _Failure(_Model):
    at: str = Field(pattern=r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
    why: str = Field(max_length=300)


class _Failed(_Model):
    format: Literal[1] = 1
    failed: dict[str, _Failure] = Field(default={}, max_length=MAX_FAILED)


class AssetList(_Model):
    """One kept page of a list: the game, the kind, when it was fetched,
    its pictures, which page it is, the list's `total` and whether a page
    follows (`more`). A list kept before pages were read (M23-17) reads as
    page 0; whether a page follows it is unknown when it is full
    (`may_have_more`)."""

    format: Literal[1] = 1
    game_id: int = _ID
    asset_type: art.AssetType
    fetched_at: str = Field(pattern=r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
    assets: list[SgdbAsset] = Field(default=[], max_length=MAX_LIST_ITEMS)
    page: int = Field(default=0, ge=0, lt=MAX_LIST_PAGES)
    total: int | None = Field(default=None, ge=0)
    more: bool = False

    def age(self, now: datetime) -> timedelta:
        fetched = datetime.fromisoformat(self.fetched_at)  # "Z": UTC
        return now - fetched

    @property
    def may_have_more(self) -> bool:
        """Whether a page may follow: `more`, or, for a list kept before
        pages were read (no `page` in its file), a full page, so a pick on
        the page after it is looked for there and not taken as gone."""
        legacy = "page" not in self.model_fields_set
        return self.more or (legacy and len(self.assets) >= API_PAGE_SIZE)

    @property
    def ends_list(self) -> bool:
        """Whether this page is the list's last, so a picture on none of
        the pages up to it is gone. `more` is cut off at the last page
        wowlab reads (page `MAX_LIST_PAGES` - 1), so there it ends the
        list only when the list's `total` fits in `MAX_LIST_ITEMS`; past
        item 500 a picture is not known to be gone (M25-30)."""
        if self.may_have_more:
            return False
        if self.page < MAX_LIST_PAGES - 1:
            return True
        return self.total is not None and self.total <= MAX_LIST_ITEMS


def _stamp(now: datetime) -> str:
    return now.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


class SgdbCache:
    """The kept searches (for good) and lists (30 days) under `root`
    (default `cache_dir()`). A kept file that cannot be read is taken as
    absent, and replaced by the next fetch."""

    _WHAT = "SteamGridDB's kept lists"

    def __init__(self, root: Path | None = None) -> None:
        self._root = root

    @property
    def root(self) -> Path:
        return self._root if self._root is not None else cache_dir()

    def _read(self, path: Path) -> bytes | None:
        if not (path.parent.exists() or path.parent.is_symlink()):
            return None
        try:
            _refuse_place(path.parent, self._WHAT)
            return _read_private(path, owner_only=False)
        except SgdbError:
            return None

    def _games(self) -> _Games:
        data = self._read(self.root / _GAMES_FILE)
        if data is None:
            return _Games()
        try:
            return _Games.model_validate_json(data)
        except ValidationError:
            return _Games()

    def game(self, term: str) -> GameHit | None:
        return self._games().games.get(term)

    def keep_game(self, term: str, hit: GameHit) -> None:
        games = self._games()
        kept = _Games(games={**games.games, term: hit})
        _write_private(
            self.root / _GAMES_FILE, kept.model_dump_json().encode(), self._WHAT, outside=False
        )

    def _list_path(self, game_id: int, asset_type: art.AssetType, page: int = 0) -> Path:
        # Page 0 keeps the name it had before pages were read.
        tail = f"-{int(page)}" if page else ""
        return self.root / _LISTS / f"{int(game_id)}-{asset_type}{tail}.json"

    def assets(self, game_id: int, asset_type: art.AssetType, page: int = 0) -> AssetList | None:
        """The kept page ``page`` of a list, or None."""
        data = self._read(self._list_path(game_id, asset_type, page))
        if data is None:
            return None
        try:
            kept = AssetList.model_validate_json(data)
        except ValidationError:
            return None
        if kept.game_id != game_id or kept.asset_type != asset_type or kept.page != page:
            return None
        if any(a.asset_type != asset_type for a in kept.assets):
            return None
        return kept

    def keep_assets(self, kept: AssetList) -> None:
        _write_private(
            self._list_path(kept.game_id, kept.asset_type, kept.page),
            kept.model_dump_json().encode(),
            self._WHAT,
            outside=False,
        )

    def _failed(self) -> _Failed:
        data = self._read(self.root / _FAILED_FILE)
        if data is None:
            return _Failed()
        try:
            return _Failed.model_validate_json(data)
        except ValidationError:
            return _Failed()

    def failed(self, key: str, now: datetime) -> str | None:
        """Why the picture `key` could not be had, when that was under
        `FAILED_TTL` ago; else None."""
        kept = self._failed().failed.get(key)
        if kept is None:
            return None
        at = datetime.fromisoformat(kept.at)
        return kept.why if timedelta(0) <= now - at < FAILED_TTL else None

    def keep_failure(self, key: str, why: str, now: datetime) -> None:
        """Note that the picture `key` could not be had, and why; failures
        older than `FAILED_TTL` are dropped, and at most `MAX_FAILED` kept."""
        live = {
            k: v
            for k, v in self._failed().failed.items()
            if timedelta(0) <= now - datetime.fromisoformat(v.at) < FAILED_TTL and k != key
        }
        live[key] = _Failure(at=_stamp(now), why=why[:300])
        newest = dict(sorted(live.items(), key=lambda kv: kv[1].at)[-MAX_FAILED:])
        _write_private(
            self.root / _FAILED_FILE,
            _Failed(failed=newest).model_dump_json().encode(),
            self._WHAT,
            outside=False,
        )


# ─── the budget ──────────────────────────────────────────────────────────────


# The clock and the pause a `Budget` uses unless given its own; a test
# replaces them.
_monotonic = time.monotonic
_sleep = time.sleep


_wall = time.time

if sys.platform == "win32":  # pragma: no cover - Windows only
    import msvcrt

    def _lock_fd(fd: int) -> None:
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_LOCK, 1)

    def _unlock_fd(fd: int) -> None:
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)

else:
    import fcntl

    def _lock_fd(fd: int) -> None:
        fcntl.flock(fd, fcntl.LOCK_EX)

    def _unlock_fd(fd: int) -> None:
        fcntl.flock(fd, fcntl.LOCK_UN)


@contextmanager
def _shared_slot(path: Path) -> Iterator[int]:
    """Hold the advisory lock on `path` (made 0600 in a 0700 folder, never
    in an install or through a link), which every wowlab process asking
    SteamGridDB shares; yields its descriptor."""
    _private_folder(path.parent, "SteamGridDB's request lock", outside=False)
    fd = os.open(path, os.O_RDWR | os.O_CREAT | _O_NOFOLLOW | _O_BINARY, 0o600)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise SgdbError(f"{path} is not a plain file; it was not used")
        _lock_fd(fd)
        try:
            yield fd
        finally:
            _unlock_fd(fd)
    finally:
        os.close(fd)


def _last_shared(fd: int) -> float | None:
    os.lseek(fd, 0, os.SEEK_SET)
    try:
        value = float(os.read(fd, 64).decode("ascii").strip())
    except (UnicodeDecodeError, ValueError):
        return None
    return value if value == value else None  # NaN reads as none


def _note_shared(fd: int, when: float) -> None:
    os.lseek(fd, 0, os.SEEK_SET)
    os.ftruncate(fd, 0)
    os.write(fd, f"{when:.6f}\n".encode("ascii"))


class Budget:
    """At most `limit` requests, one at a time (a lock is held through
    each), their starts at least `interval` seconds apart.

    With `shared` (a lock file; `SgdbClient` gives `cache_dir()`'s
    `requests.lock`), every process that asks SteamGridDB holds the same
    advisory lock through each request, and the file keeps when the last
    one began (wall-clock seconds), so separate `art fill` runs (the UI
    allows several at once) are made one at a time and `interval` apart
    too. A time in the file more than a minute ahead (the clock was set
    back) is not waited for."""

    def __init__(
        self,
        limit: int = MAX_REQUESTS,
        interval: float = MIN_INTERVAL_S,
        *,
        shared: Path | None = None,
        clock: Callable[[], float] | None = None,
        wall: Callable[[], float] | None = None,
        sleep: Callable[[float], None] | None = None,
        per: str = "fill",
    ) -> None:
        self.limit = limit
        self.interval = interval
        self.per = per
        self.used = 0
        self.shared = shared
        self._clock = clock if clock is not None else _monotonic
        self._wall = wall if wall is not None else _wall
        self._sleep = sleep if sleep is not None else _sleep
        self._last: float | None = None
        self._lock = threading.Lock()

    @contextmanager
    def request(self) -> Iterator[None]:
        """Hold the one request slot; refused with `BudgetSpentError` when
        the fill has used them all."""
        with self._lock:
            if self.used >= self.limit:
                raise BudgetSpentError(
                    f"wowlab asks SteamGridDB at most {self.limit} times per {self.per}; "
                    f"the rest waits for the next {self.per}"
                )
            if self.shared is None:
                self._wait(None)
                self._began()
                yield
                return
            with _shared_slot(self.shared) as fd:
                self._wait(_last_shared(fd))
                self._began()
                _note_shared(fd, self._wall())
                yield

    def _wait(self, shared_last: float | None) -> None:
        waits = [0.0]
        if self._last is not None:
            waits.append(self._last + self.interval - self._clock())
        if shared_last is not None:
            since = self._wall() - shared_last
            if since > -60.0:
                waits.append(self.interval - since)
        wait = min(max(waits), self.interval)
        if wait > 0:
            self._sleep(wait)

    def _began(self) -> None:
        self.used += 1
        self._last = self._clock()


# ─── the client ──────────────────────────────────────────────────────────────


def _status_error(status: int) -> SgdbError:
    if status == 401:
        return SgdbKeyError(
            "SteamGridDB did not accept the key (wowlab art key set keeps a new one)"
        )
    if status == 403:
        return SgdbError("SteamGridDB refused the request (403)")
    if status == 429:
        return SgdbError("SteamGridDB asked wowlab to slow down; try again later")
    return SgdbError(f"SteamGridDB answered with status {status}")


class SgdbClient:
    """Asks SteamGridDB, within one `Budget`, and keeps what it lists in
    an `SgdbCache`. `key` may be None: then only the kept searches and
    lists are read, and a request that would need the API raises
    `SgdbKeyError` without asking. It takes no opener of its own:
    `httpsget` makes one per request that refuses every redirect (M22-32).
    `browsing` gives the default budget the art picker's limit
    (`BROWSE_MAX_REQUESTS` per click) instead of a fill's."""

    def __init__(
        self,
        key: ApiKey | None,
        *,
        cache: SgdbCache | None = None,
        budget: Budget | None = None,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
        browsing: bool = False,
    ) -> None:
        self._key = key
        self.cache = cache if cache is not None else SgdbCache()
        if budget is None:
            shared = self.cache.root / _LOCK_FILE
            budget = (
                Budget(BROWSE_MAX_REQUESTS, shared=shared, per="click")
                if browsing
                else Budget(shared=shared)
            )
        self.budget = budget
        self._now = now

    def now(self) -> datetime:
        return self._now()

    @property
    def has_key(self) -> bool:
        return self._key is not None

    def _api(self, url: str) -> bytes:
        if self._key is None:
            raise SgdbKeyError("no SteamGridDB key is kept (wowlab art key set keeps one)")
        with self.budget.request():
            reply = httpsget.fetch(
                url,
                hosts={API_HOST},
                max_bytes=MAX_JSON_BYTES,
                headers={"Accept": "application/json", "User-Agent": USER_AGENT},
                private=self._key.header(),
                timeout=REQUEST_TIMEOUT_S,
                deadline_s=API_DEADLINE_S,
                follow_redirects=False,
            )
        if reply.status != 200:
            raise _status_error(reply.status)
        if reply.too_large:
            raise SgdbReplyError("SteamGridDB's answer is larger than wowlab reads")
        return reply.body

    def game(self, term: str = SEARCH_TERM) -> GameHit | None:
        """The game a search for `term` finds (the one named exactly so,
        else the first), from the kept searches when there; kept for good."""
        kept = self.cache.game(term)
        if kept is not None:
            return kept
        hits = parse_search(self._api(search_url(term)))
        hit = next((h for h in hits if h.name.casefold() == term.casefold()), None)
        hit = hit or (hits[0] if hits else None)
        if hit is not None:
            self.cache.keep_game(term, hit)
        return hit

    def list_page(self, game_id: int, asset_type: art.AssetType, page: int = 0) -> AssetList:
        """Page ``page`` of the game's pictures of one kind: the kept page
        when under 30 days old (or, with no key, of any age), else asked
        for and kept."""
        kept = self.cache.assets(game_id, asset_type, page)
        now = self._now()
        if kept is not None and (self._key is None or kept.age(now) < LIST_TTL):
            return kept
        read = parse_page(self._api(list_url(game_id, asset_type, page)), asset_type, page)
        fresh = AssetList(
            game_id=game_id,
            asset_type=asset_type,
            fetched_at=_stamp(now),
            assets=read.assets,
            page=page,
            total=read.total,
            more=read.more,
        )
        self.cache.keep_assets(fresh)
        return fresh

    def assets(self, game_id: int, asset_type: art.AssetType) -> list[SgdbAsset]:
        """The first page of the game's pictures of one kind (`list_page`)."""
        return self.list_page(game_id, asset_type, 0).assets

    def find(self, game_id: int, asset_type: art.AssetType, asset_id: int) -> SgdbAsset | None:
        """The picture ``asset_id`` of a list, looked for page by page
        (each kept or asked for, as `list_page`) while the list has more;
        None when no page has it."""
        return self.locate(game_id, asset_type, asset_id)[0]

    def locate(
        self,
        game_id: int,
        asset_type: art.AssetType,
        asset_id: int,
        pages: int = MAX_LIST_PAGES,
    ) -> tuple[SgdbAsset | None, bool]:
        """`find` on the first ``pages`` pages of a list only (1 to
        `MAX_LIST_PAGES`), and whether the pages read were the whole list:
        a picture not on a whole list is gone; one not on the first
        ``pages`` pages of a list that goes on may only be further down."""
        for page in range(min(max(int(pages), 1), MAX_LIST_PAGES)):
            kept = self.list_page(game_id, asset_type, page)
            found = next((a for a in kept.assets if a.id == asset_id), None)
            if found is not None:
                return found, True
            if not kept.may_have_more:
                return None, kept.ends_list
        return None, False

    def download(
        self, asset: SgdbAsset, *, small: bool = False
    ) -> tuple[bytes, imagesniff.Sniffed, bool]:
        """The picture's bytes (its `thumb` when `small` and it has one;
        the third value says which), at most 6 MiB, within
        `DOWNLOAD_DEADLINE_S`, passed by the sniffer. The key is never sent
        with it. A picture the server will not give (a status other than
        200, 429 or 5xx) or that is refused raises `SgdbImageError`."""
        thumb = bool(small and asset.thumb)
        url = check_image_url(asset.thumb if thumb and asset.thumb else asset.url)
        with self.budget.request():
            reply = httpsget.fetch(
                url,
                hosts={CDN_HOST},
                max_bytes=MAX_IMAGE_BYTES,
                headers={"User-Agent": USER_AGENT},
                timeout=REQUEST_TIMEOUT_S,
                deadline_s=DOWNLOAD_DEADLINE_S,
                follow_redirects=False,
            )
        if reply.status != 200:
            said = f"SteamGridDB's picture server answered with status {reply.status}"
            if reply.status == 429 or reply.status >= 500:
                raise SgdbError(said)
            raise SgdbImageError(said)
        if reply.too_large:
            raise SgdbImageError("the picture is larger than the 6 MiB wowlab takes")
        sniffed = imagesniff.sniff(reply.body)
        if isinstance(sniffed, imagesniff.Refused):
            raise SgdbImageError(f"the picture was refused: {sniffed.detail}")
        return reply.body, sniffed, thumb


# ─── the two sides `wowlab_core.art` asks ────────────────────────────────────


def _failure_key(asset: SgdbAsset, *, thumb: bool) -> str:
    """The name a failed download is kept under: the store id, and which copy."""
    return f"{asset.store_id}-thumb" if thumb else asset.store_id


def _slot_kinds(slot: Slot) -> tuple[art.AssetType, ...]:
    return _SLOT_ORDER[slot]


def _top(assets: Sequence[SgdbAsset]) -> SgdbAsset | None:
    """The highest score, the list's order breaking a tie."""
    best: SgdbAsset | None = None
    for a in assets:
        if best is None or a.score > best.score:
            best = a
    return best


class SgdbGameSource:
    """`art.GameArtSource` from the kept searches and lists only: it needs
    no key and asks nothing."""

    def __init__(self, cache: SgdbCache | None = None, term: str = SEARCH_TERM) -> None:
        self.cache = cache if cache is not None else SgdbCache()
        self.term = term

    def _pages(self, asset_type: art.AssetType) -> tuple[list[SgdbAsset], bool] | None:
        """The kept pages of a list, from page 0 on while each says more
        follows and the next is kept, each picture once; and whether they
        are the whole list (the last kept page says none follows). None
        when page 0 is not kept."""
        game = self.cache.game(self.term)
        if game is None:
            return None
        out: list[SgdbAsset] = []
        seen: set[int] = set()
        for page in range(MAX_LIST_PAGES):
            kept = self.cache.assets(game.id, asset_type, page)
            if kept is None:
                return (out, False) if page else None
            for a in kept.assets:
                if a.id not in seen:
                    seen.add(a.id)
                    out.append(a)
            if not kept.may_have_more:
                return out, kept.ends_list
        return out, False

    def _kept(self, asset_type: art.AssetType) -> list[SgdbAsset] | None:
        pages = self._pages(asset_type)
        return None if pages is None else pages[0]

    def _first_page(self, asset_type: art.AssetType) -> list[SgdbAsset]:
        game = self.cache.game(self.term)
        kept = None if game is None else self.cache.assets(game.id, asset_type, 0)
        return [] if kept is None else kept.assets

    def top(self, slot: Slot, facts: art.CharacterFacts) -> art.GameAsset | None:
        for kind in _slot_kinds(slot):
            best = _top(self._first_page(kind))
            if best is not None:
                return art.GameAsset(asset_type=kind, asset_id=best.id, author=best.author)
        return None

    def gone(self) -> frozenset[str]:
        """The picks of a kind whose whole list is kept (every page) that
        the list no longer has. A pick not on the pages kept so far is not
        gone: a fill looks for it on the pages after them."""
        lists: dict[art.AssetType, set[int]] = {}
        for kind in _PATHS:
            pages = self._pages(kind)
            if pages is not None and pages[1]:
                lists[kind] = {a.id for a in pages[0]}
        try:
            picks = art.load_picks().pick
        except art.ArtError:
            return frozenset()
        return frozenset(
            p.store_id
            for p in picks
            if p.asset_type in lists and p.asset_id not in lists[p.asset_type]
        )

    def choices(self, slot: Slot) -> list[art.GameAsset]:
        return [
            art.GameAsset(asset_type=kind, asset_id=a.id, author=a.author)
            for kind in _slot_kinds(slot)
            for a in self._kept(kind) or []
        ]


NO_KEY = "no SteamGridDB key is kept (wowlab art key set keeps one)"


class SgdbFiller:
    """`art.Filler` for SteamGridDB: one per `art fill` run, so the run's
    requests share one `Budget`. For each slot it is asked, it tries the
    wanted pictures in their order (a pick, then the game's top picture)
    and stores the first it can get."""

    def __init__(
        self,
        store: ArtStore,
        *,
        key: Callable[[], ApiKey | None] = read_key,
        client: Callable[[ApiKey | None], SgdbClient] | None = None,
        term: str = SEARCH_TERM,
    ) -> None:
        self._store = store
        self._key = key
        self._make = client if client is not None else (lambda k: SgdbClient(k))
        self._client: SgdbClient | None = None
        self._key_problem: str | None = None
        self._term = term

    @property
    def source(self) -> Literal["steamgriddb"]:
        return "steamgriddb"

    def _get_client(self) -> SgdbClient | None:
        if self._client is None and self._key_problem is None:
            try:
                key = self._key()
            except SgdbError as exc:
                self._key_problem = str(exc)
                return None
            if key is None:
                self._key_problem = NO_KEY
                return None
            self._client = self._make(key)
        return self._client

    def _outcome(
        self,
        slot: art.ArtSlot,
        state: Literal["filled", "nothing", "not_available", "failed"],
        detail: str | None = None,
        added: Sequence[str] = (),
    ) -> art.FillOutcome:
        return art.FillOutcome(
            source="steamgriddb", slot=slot, state=state, detail=detail, added=list(added)
        )

    def fill(
        self, slot: art.ArtSlot, facts: art.CharacterFacts, wanted: Sequence[art.Candidate]
    ) -> art.FillOutcome:
        store_slot = art.store_slot_of(slot)
        if store_slot is None:
            return self._outcome(slot, "nothing", "SteamGridDB has no pictures for this slot")
        client = self._get_client()
        if client is None:
            return self._outcome(slot, "not_available", self._key_problem)
        try:
            return self._fill(client, slot, store_slot, wanted)
        except (SgdbError, httpsget.HttpsGetError, ArtStoreError) as exc:
            return self._outcome(slot, "failed", str(exc))

    def _fill(
        self,
        client: SgdbClient,
        slot: art.ArtSlot,
        store_slot: Slot,
        wanted: Sequence[art.Candidate],
    ) -> art.FillOutcome:
        game = client.game(self._term)
        if game is None:
            return self._outcome(slot, "nothing", f"SteamGridDB has no game named {self._term}")
        gone: list[str] = []
        deep: list[str] = []
        far: list[str] = []
        skipped: list[str] = []
        for cand in wanted:
            if cand.asset_type is not None and cand.asset_id is not None:
                kinds: tuple[art.AssetType, ...] = (cand.asset_type,)
            else:
                kinds = _slot_kinds(store_slot)
            for kind in kinds:
                whole = True
                # A packaged pick is looked for on its list's first
                # `PICK_PAGES` pages; any other picture by id (a pin, which
                # the picker may show from any page wowlab reads) on all of
                # them, as before M25-30, within the same budget.
                is_pick = cand.source == "pick"
                if cand.asset_id is not None:
                    pages = PICK_PAGES if is_pick else MAX_LIST_PAGES
                    asset, whole = client.locate(game.id, kind, cand.asset_id, pages)
                else:
                    asset = _top(client.assets(game.id, kind))
                if asset is None:
                    if cand.asset_id is not None:
                        named = art.sgdb_asset_id(kind, cand.asset_id)
                        (gone if whole else deep if is_pick else far).append(named)
                    continue
                small = store_slot in SMALL_SLOTS
                tried = _failure_key(asset, thumb=bool(small and asset.thumb))
                now = client.now()
                if client.cache.failed(tried, now) is not None:
                    skipped.append(asset.store_id)
                    continue
                try:
                    data, sniffed, thumb = client.download(asset, small=small)
                except (SgdbImageError, httpsget.HttpsRefusedError) as exc:
                    client.cache.keep_failure(tried, str(exc), now)
                    raise
                stored = self._store.put(
                    data,
                    sniffed,
                    source="steamgriddb",
                    author=asset.author,
                    asset_id=asset.store_id,
                    thumb=thumb,
                )
                return self._outcome(slot, "filled", added=[stored.entry.sha256])
        said = []
        if gone:
            said.append(f"no longer on SteamGridDB: {', '.join(gone)}")
        if deep:
            said.append(
                f"not on the first {PICK_PAGES} pages of SteamGridDB's list (its first"
                f" {PICK_PAGES * API_PAGE_SIZE} pictures), where a fill looks for a pick,"
                f" and not looked for further: {', '.join(deep)}"
            )
        if far:
            said.append(
                f"not on the {MAX_LIST_PAGES} pages of SteamGridDB's list wowlab reads (its"
                f" first {MAX_LIST_ITEMS} pictures): {', '.join(far)}"
            )
        if skipped:
            said.append(f"refused in the last day, not asked again yet: {', '.join(skipped)}")
        detail = "; ".join(said) or "SteamGridDB lists no picture for this slot"
        return self._outcome(slot, "nothing", detail)


# ─── browsing, for the art picker (M23-17) ───────────────────────────────────

BrowseState = Literal["stored", "fetched", "failed", "not_fetched"]
MAX_BROWSE_PAGES = 2 * MAX_LIST_ITEMS // BROWSE_PAGE  # two lists of 500, 20 a page


class BrowseItem(_Model):
    """One picture of a browse page, in its list's order.

    ``state``: ``stored`` (a copy was in the art store already),
    ``fetched`` (this call stored one), ``failed`` (refused now or in the
    last day; ``detail`` says why) or ``not_fetched`` (no key, the art
    level, or the call's requests were spent; ``BrowseResult.problem``
    says which). ``sha256``, ``url`` and ``thumb`` describe the stored
    copy (``thumb``: a small copy). ``slots`` are the slots the picture's
    list serves; ``fits`` those its stored copy shows in as it is (a small
    copy only the small slots; pinned to a large one it stands for the
    full-size picture, which `art fill` then gets)."""

    asset_type: art.AssetType
    asset_id: int = _ID
    store_id: str
    author: str | None = None
    state: BrowseState
    sha256: str | None = None
    url: str | None = None
    thumb: bool = False
    slots: list[Slot]
    fits: list[Slot] = []
    detail: str | None = None


class BrowseResult(_Model):
    """One browse page of a slot's SteamGridDB pictures: ``page`` (0
    first), up to ``page_size`` ``items``, whether a page follows
    (``more``), the requests this call made (``requests``) against its
    ``limit``, and why nothing or not everything was fetched
    (``problem``)."""

    slot: Slot
    page: int = Field(ge=0)
    page_size: int = BROWSE_PAGE
    items: list[BrowseItem]
    more: bool
    requests: int = Field(ge=0)
    limit: int = BROWSE_MAX_REQUESTS
    problem: str | None = None


def _stored_copies(store: ArtStore) -> dict[tuple[str, bool], ImageEntry]:
    out: dict[tuple[str, bool], ImageEntry] = {}
    for e in sorted(store.index().images, key=lambda e: e.order):
        if e.source == "steamgriddb" and e.asset_id is not None:
            out.setdefault((e.asset_id, e.thumb), e)
    return out


def _browse_item(
    asset: SgdbAsset, entry: ImageEntry | None, state: BrowseState, detail: str | None = None
) -> BrowseItem:
    return BrowseItem(
        asset_type=asset.asset_type,
        asset_id=asset.id,
        store_id=asset.store_id,
        author=asset.author,
        state=state,
        sha256=entry.sha256 if entry else None,
        url=art.art_url(entry) if entry else None,
        thumb=entry.thumb if entry else False,
        slots=art.slots_for_asset(asset.asset_type),
        fits=art.fits(entry) if entry else [],
        detail=detail,
    )


def _listing(
    client: SgdbClient, game_id: int, slot: Slot, end: int, listed: list[SgdbAsset]
) -> bool:
    """Put the slot's pictures (its lists in `_SLOT_ORDER`, page after
    page) into ``listed`` until there are more than ``end``; whether any
    follow. What was listed before a page could not be read stays."""
    seen: set[str] = set()
    for kind in _slot_kinds(slot):
        for page in range(MAX_LIST_PAGES):
            if len(listed) > end:
                return True
            kept = client.list_page(game_id, kind, page)
            for a in kept.assets:
                if a.store_id not in seen:
                    seen.add(a.store_id)
                    listed.append(a)
            if not kept.may_have_more:
                break
    return len(listed) > end


def browse(
    store: ArtStore,
    slot: Slot,
    page: int = 0,
    *,
    refused: str | None = None,
    key: Callable[[], ApiKey | None] = read_key,
    client: Callable[[ApiKey | None], SgdbClient] | None = None,
    term: str = SEARCH_TERM,
) -> BrowseResult:
    """Browse page ``page`` of a slot's SteamGridDB pictures for the art
    picker: the pictures ``page * BROWSE_PAGE`` on, at most `BROWSE_PAGE`,
    from the slot's lists (read page by page, kept as a fill keeps them),
    each one's small copy fetched into the art store when none is there
    (as a thumbnail, under its `asset_id`; the full size when the list
    has no small copy), through the sniffer, the 6 MiB cap, the deadline
    and the failure cache. One call makes at most `BROWSE_MAX_REQUESTS`
    requests, lists included, one at a time, a second apart, on the lock
    every wowlab process shares. With ``refused`` (why nothing may be
    fetched: the art level) or no key, the key is not read or not there and
    nothing is asked: the kept lists and the store answer alone."""
    page = int(page)
    if not 0 <= page < MAX_BROWSE_PAGES:
        raise SgdbError(f"wowlab browses pages 0 to {MAX_BROWSE_PAGES - 1}, not {page}")
    problem: str | None = refused
    api_key: ApiKey | None = None
    if refused is None:
        try:
            api_key = key()
        except SgdbError as exc:
            problem = str(exc)
        else:
            problem = None if api_key is not None else NO_KEY
    made = client if client is not None else (lambda k: SgdbClient(k, browsing=True))
    sgdb = made(api_key)
    start, end = page * BROWSE_PAGE, (page + 1) * BROWSE_PAGE
    listed: list[SgdbAsset] = []
    more = False
    try:
        game = sgdb.game(term)
        if game is None:
            problem = f"SteamGridDB has no game named {term}"
        else:
            more = _listing(sgdb, game.id, slot, end, listed)
    except (SgdbError, httpsget.HttpsGetError) as exc:
        problem = problem or str(exc)
        more = len(listed) >= end  # a page could not be read: more may follow
    copies = _stored_copies(store)
    items: list[BrowseItem] = []
    fetching = api_key is not None and problem is None
    for asset in listed[start:end]:
        entry = copies.get((asset.store_id, True)) or copies.get((asset.store_id, False))
        if entry is not None:
            items.append(_browse_item(asset, entry, "stored"))
            continue
        tried = _failure_key(asset, thumb=bool(asset.thumb))
        now = sgdb.now()
        why = sgdb.cache.failed(tried, now)
        if why is not None:
            items.append(_browse_item(asset, None, "failed", why))
            continue
        if not fetching:
            items.append(_browse_item(asset, None, "not_fetched"))
            continue
        try:
            data, sniffed, thumb = sgdb.download(asset, small=True)
        except (SgdbImageError, httpsget.HttpsRefusedError) as exc:
            sgdb.cache.keep_failure(tried, str(exc), now)
            items.append(_browse_item(asset, None, "failed", str(exc)))
            continue
        except (SgdbError, httpsget.HttpsGetError) as exc:
            # The requests are spent, or SteamGridDB is busy or refuses
            # the key: the rest waits for the next click.
            problem, fetching = str(exc), False
            items.append(_browse_item(asset, None, "not_fetched"))
            continue
        try:
            stored = store.put(
                data,
                sniffed,
                source="steamgriddb",
                author=asset.author,
                asset_id=asset.store_id,
                thumb=thumb,
            )
        except ArtStoreError as exc:
            problem, fetching = str(exc), False
            items.append(_browse_item(asset, None, "not_fetched"))
            continue
        items.append(_browse_item(asset, stored.entry, "fetched"))
    return BrowseResult(
        slot=slot,
        page=page,
        items=items,
        more=more,
        requests=sgdb.budget.used,
        limit=sgdb.budget.limit,
        problem=problem,
    )
