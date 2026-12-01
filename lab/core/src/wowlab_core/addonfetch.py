"""addonfetch: the parts every addon source shares (M25-24, ADR-0043).

ADR-0043 lets wowlab ask GitHub, Wago and CurseForge about addon updates, on
the player's click. This module holds what each source's reader uses, so the
rules are written once:

- **The sites and their hosts** come from the packaged data file
  `addon_sources.toml`, each host with a provenance row, and each source
  with a note of when its terms were read (`load_sources`). A source not in
  the file is never asked; a host not listed for a source is never reached.
- **Requests** go through `httpsget` (stdlib `urllib`, https only,
  certificates checked, no proxy from the environment). `get_json` asks an
  `api` host of the source and follows a redirect only to another `api`
  host of the same source; `Authorization` never goes with a redirect (the
  key is a `PrivateHeader` bound to the host asked, sent unredirected, and
  the redirect handler drops the name too). Every request names wowlab and
  its version (`USER_AGENT`), reads at most `MAX_JSON_BYTES` and ends within
  `API_DEADLINE_S`; a larger answer is refused, never cut and parsed.
- **Keys** are the player's own, set only in a terminal
  (`wowlab addons key set <source>`; the UI refuses it), kept one file per
  source under `user_config_path("wowlab")/addon-keys/` (0600, the folder
  0700), never in argv, a log, a report or `repr`. A key file other users
  of this computer can read is refused (POSIX). The folder and the file are
  refused in a game install and through a link.
- **The trigger** is the caller's: nothing here runs at start, on a timer
  or in the background. `wowlab addons updates` is the one command that
  asks, and only about the addons it is given (ADR-0043 (3), (4)).

Nothing here reads or writes the install (L1, L2).
"""

from __future__ import annotations

import importlib.resources
import json
import os
import re
import stat
import tomllib
import uuid
from collections.abc import Callable, Mapping
from functools import cache
from pathlib import Path
from typing import Any, Literal, override

import platformdirs
from pydantic import BaseModel, ConfigDict, Field

from wowlab_core import __version__, httpsget
from wowlab_core.errors import WowlabError
from wowlab_core.lookstore import LookLocationError, refuse_install
from wowlab_core.snapshot import make_private_dirs

__all__ = [
    "API_DEADLINE_S",
    "KEY_FOLDER",
    "MAX_JSON_BYTES",
    "USER_AGENT",
    "AddonFetchError",
    "AddonKeyError",
    "AddonKeyExposedError",
    "Host",
    "JsonGetter",
    "Source",
    "SourceKey",
    "SourceReply",
    "get_json",
    "has_key",
    "key_dir",
    "key_path",
    "load_sources",
    "read_key",
    "remove_key",
    "save_key",
    "source",
]

USER_AGENT = f"wowlab/{__version__}"
MAX_JSON_BYTES = 2 * 1024 * 1024
REQUEST_TIMEOUT_S = 15.0
API_DEADLINE_S = 20.0
KEY_FOLDER = "addon-keys"
_MAX_KEY_FILE_BYTES = 64 * 1024
_O_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
_O_BINARY = getattr(os, "O_BINARY", 0)
_O_NONBLOCK = getattr(os, "O_NONBLOCK", 0)
_SOURCE_ID = re.compile(r"[a-z][a-z0-9]{1,31}")
_WHAT = "addon source keys"


class AddonFetchError(WowlabError):
    """Something an addon source, or wowlab's own key files, did not give."""


class AddonKeyError(AddonFetchError):
    """A key could not be kept, read or used."""


class AddonKeyExposedError(AddonKeyError):
    """The key's file can be read by other users of this computer (POSIX)."""


# ─── the sources ─────────────────────────────────────────────────────────────


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Host(_Model):
    host: str
    role: Literal["api", "download"]
    recorded: str  # the provenance row: where and when the host was seen


class Source(_Model):
    """One site of `addon_sources.toml`."""

    id: str
    name: str
    key: Literal["optional", "required"]
    key_name: str
    key_pattern: str
    key_header: str
    key_prefix: str = ""
    terms: str
    terms_read: str
    hosts: tuple[Host, ...] = Field(alias="host")

    @property
    def api_hosts(self) -> frozenset[str]:
        return frozenset(h.host for h in self.hosts if h.role == "api")

    @property
    def download_hosts(self) -> frozenset[str]:
        return frozenset(h.host for h in self.hosts if h.role == "download")


def _check_sources(sources: Mapping[str, Source]) -> None:
    for sid, src in sources.items():
        if not _SOURCE_ID.fullmatch(sid):
            raise ValueError(f"addon source id {sid!r} is not a lower-case word")
        if not src.api_hosts:
            raise ValueError(f"addon source {sid} lists no api host")
        for host in src.hosts:
            if host.host != host.host.lower() or "/" in host.host or ":" in host.host:
                raise ValueError(f"addon source {sid}: {host.host!r} is not a plain host name")
            if not host.recorded.strip():
                raise ValueError(f"addon source {sid}: {host.host} has no provenance row")
        if not src.terms_read.strip():
            raise ValueError(f"addon source {sid}: its terms were not noted as read")
        re.compile(src.key_pattern)


def load_sources(text: str | None = None) -> dict[str, Source]:
    """The sources of `addon_sources.toml` (or of `text`), by id."""
    if text is None:
        return dict(_packaged())
    return _parse(text)


@cache
def _packaged() -> Mapping[str, Source]:
    text = (importlib.resources.files("wowlab_core") / "addon_sources.toml").read_text(
        encoding="utf-8"
    )
    return _parse(text)


def _parse(text: str) -> dict[str, Source]:
    raw = tomllib.loads(text).get("sources", {})
    sources = {sid: Source.model_validate({"id": sid, **entry}) for sid, entry in raw.items()}
    _check_sources(sources)
    return sources


def source(source_id: str) -> Source:
    """The packaged source `source_id`; an unknown one is refused with the
    list of those wowlab asks."""
    sources = load_sources()
    found = sources.get(source_id.strip().lower())
    if found is None:
        known = ", ".join(sorted(sources)) or "none"
        raise AddonFetchError(f"wowlab does not ask {source_id!r} about addons; it asks: {known}")
    return found


# ─── the keys ────────────────────────────────────────────────────────────────


class SourceKey:
    """A player's key for one source. `repr` and `str` never show it; it
    cannot be pickled or copied."""

    __slots__ = ("_value", "source_id")

    def __init__(self, src: Source, value: str) -> None:
        if not re.fullmatch(src.key_pattern, value):
            raise AddonKeyError(
                f"that is not a {src.key_name} as {src.name} shows it; nothing was kept"
            )
        self.source_id = src.id
        self._value = value

    def value(self) -> str:
        return self._value

    def header(self, src: Source, host: str) -> httpsget.PrivateHeader:
        """The key's header, bound to `host` (one of the source's api hosts)."""
        if src.id != self.source_id or host not in src.api_hosts:
            raise AddonKeyError("a key goes only to its own source's API")
        return httpsget.PrivateHeader(host, src.key_header, f"{src.key_prefix}{self._value}")

    @override
    def __repr__(self) -> str:
        return f"SourceKey({self.source_id}, <hidden>)"

    @override
    def __str__(self) -> str:
        return self.__repr__()

    @override
    def __reduce_ex__(self, protocol: Any) -> Any:
        raise TypeError("a key is never pickled or copied")


def key_dir() -> Path:
    """`<user config dir>/wowlab/addon-keys`, read at call time."""
    return platformdirs.user_config_path("wowlab") / KEY_FOLDER


def key_path(source_id: str) -> Path:
    """The file that holds one source's key."""
    if not _SOURCE_ID.fullmatch(source_id):
        raise AddonKeyError(f"{source_id!r} is not an addon source")
    return key_dir() / f"{source_id}.json"


def _refuse_place(folder: Path) -> None:
    try:
        refuse_install(folder, _WHAT)
    except LookLocationError as exc:
        raise AddonKeyError(f"refused: {exc}; nothing was written or removed") from None
    if folder.is_symlink():
        raise AddonKeyError(f"{folder} is a link; wowlab writes only into a real folder")


def save_key(key: SourceKey) -> Path:
    """Keep `key` in `key_path(source)` (0600, its folder 0700), replacing
    what was there, through a new temporary file beside it moved into place.
    Refused, nothing written, in a game install or through a link."""
    path = key_path(key.source_id)
    folder = path.parent
    _refuse_place(folder)
    make_private_dirs(folder, outside=True)
    _refuse_place(folder)
    if not folder.is_dir():
        raise AddonKeyError(f"{folder} is not a folder wowlab made")
    if os.name == "posix" and stat.S_IMODE(folder.stat().st_mode) != 0o700:
        folder.chmod(0o700)
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise AddonKeyError(f"{path} is not a plain file; nothing was written")
    body = (json.dumps({"key": key.value()}) + "\n").encode("ascii")
    tmp = folder / f".{path.name}.{uuid.uuid4().hex}.tmp"
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _O_NOFOLLOW | _O_BINARY, 0o600)
        with os.fdopen(fd, "wb") as handle:
            handle.write(body)
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)
    return path


def read_key(src: Source) -> SourceKey | None:
    """The kept key for `src`, or None. A file that is not a plain one, that
    other users can read (POSIX), or that holds no key raises
    `AddonKeyError` and never quotes it."""
    path = key_path(src.id)
    folder = path.parent
    if not (folder.exists() or folder.is_symlink()):
        return None
    _refuse_place(folder)
    try:
        fd = os.open(path, os.O_RDONLY | _O_NOFOLLOW | _O_BINARY | _O_NONBLOCK)
    except FileNotFoundError:
        return None
    except OSError as exc:
        why = f" ({exc.strerror})" if exc.strerror else ""
        raise AddonKeyError(f"{path} could not be read{why}") from None
    with os.fdopen(fd, "rb") as handle:
        st = os.fstat(handle.fileno())
        if not stat.S_ISREG(st.st_mode):
            raise AddonKeyError(f"{path} is not a plain file; it was not read")
        if os.name == "posix" and st.st_mode & 0o077:
            raise AddonKeyExposedError(
                f"{path} can be read by other users of this computer, so wowlab does not use "
                f"it; run `wowlab addons key set {src.id}` again to keep it readable by you only"
            )
        data = handle.read(_MAX_KEY_FILE_BYTES + 1)
    try:
        if len(data) > _MAX_KEY_FILE_BYTES:
            raise ValueError
        value = json.loads(data.decode("utf-8"))["key"]
        if not isinstance(value, str):
            raise TypeError
        return SourceKey(src, value)
    except (ValueError, KeyError, TypeError, UnicodeDecodeError, AddonKeyError):
        raise AddonKeyError(
            f"{path} does not hold a key wowlab can use; run `wowlab addons key set {src.id}` again"
        ) from None


def has_key(src: Source) -> bool:
    """Whether a key file is there for `src` (it is not read)."""
    path = key_path(src.id)
    return path.is_file() and not path.is_symlink()


def remove_key(src: Source) -> bool:
    """Remove the kept key for `src`; whether there was one. Refused, nothing
    removed, in a game install, through a link, or for a file that is not a
    plain one."""
    path = key_path(src.id)
    folder = path.parent
    if not (folder.exists() or folder.is_symlink()):
        return False
    _refuse_place(folder)
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise AddonKeyError(f"{path} is not a plain file; it was left alone")
    try:
        path.unlink()
    except FileNotFoundError:
        return False
    return True


# ─── asking ──────────────────────────────────────────────────────────────────


class SourceReply(_Model):
    """One API answer: its status, and its JSON when it was a 200 with a
    JSON body wowlab read whole."""

    status: int
    data: Any = None


JsonGetter = Callable[[str, "SourceKey | None"], SourceReply]
"""What a reader asks through: `get_json` bound to a source, or a test's
replay of recorded replies."""


def get_json(
    src: Source,
    url: str,
    key: SourceKey | None = None,
    *,
    accept: str = "application/json",
    headers: Mapping[str, str] | None = None,
) -> SourceReply:
    """Ask `url`, which must be on one of `src`'s api hosts, for JSON.

    A redirect is followed only to another api host of `src`, and the key
    never goes with it. A 200 whose body is larger than `MAX_JSON_BYTES`, or
    is not JSON, raises `AddonFetchError`; any other status is a reply with
    no data. A refused address or redirect raises `httpsget.HttpsRefusedError`;
    a host that cannot be reached, `httpsget.HttpsUnavailableError`."""
    host = httpsget.check_url(url, src.api_hosts)
    private = None if key is None else key.header(src, host)
    sent = {"User-Agent": USER_AGENT, "Accept": accept, **(headers or {})}
    reply = httpsget.fetch(
        url,
        hosts=src.api_hosts,
        max_bytes=MAX_JSON_BYTES,
        headers=sent,
        private=private,
        timeout=REQUEST_TIMEOUT_S,
        deadline_s=API_DEADLINE_S,
        redirect_hosts=src.api_hosts,
    )
    if reply.status != 200:
        return SourceReply(status=reply.status)
    if reply.too_large:
        raise AddonFetchError(
            f"{src.name}'s answer was larger than wowlab reads ({MAX_JSON_BYTES} bytes); "
            "it was not used"
        )
    try:
        data = json.loads(reply.body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError):
        # RecursionError: a reply nested deeper than the decoder recurses.
        raise AddonFetchError(f"{src.name}'s answer was not JSON; it was not used") from None
    return SourceReply(status=200, data=data)
