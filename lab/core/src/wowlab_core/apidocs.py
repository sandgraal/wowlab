"""apidocs: the namespaced functions the client's own API documentation
lists, read from the game-data archives through `casc` (ADR-0033, M25-22).

The client ships its API documentation as one of its own addons,
`Blizzard_APIDocumentationGenerated`, inside the archives: a TOC naming
several hundred Lua files, each one table literal describing a system (its
`Namespace`, such as `C_AddOns`, and its `Functions`, each with a `Name`),
followed by a call that hands the table to the documentation browser. The
archives list those files by name hash (`casc.name_hash`), so they are found
by path, never by a hand-kept list of ids (L6), and read as the build has
them, so the answer is this build's.

Each file is read as data and never run (L3): `luatokens` splits it, and
`parse_doc` takes the strings it needs from the first table literal by
their place in it; a value that names a constant (`Enum.X`, which 31 files
at 71309 hold as a default, `files_luadata_refuses` in the derived
fixture, so `luadata`'s literal grammar refuses them) is passed over, and the call after the table is never looked at. A file that
is not named in the archives, not on this computer, or holds no table is
counted in `unread`, never guessed at.

Read only (L1): `casc` opens the archives read-only and nothing is cached.
Confirmed readable on the owner's install at 1.60.1.71309 (2026-12-07): the
TOC and all 643 files it lists, 3.6 MB, about 0.2 s after the archives are
open (`docs/LAB_FORMATS.md` §10, amendment of 2026-12-07). Whether every
build ships them is not known (**[verify]**); when one does not, `read`
raises `ApiDocsUnavailable` and the scan leaves the check out.
"""

from __future__ import annotations

from collections.abc import Mapping

from pydantic import BaseModel, ConfigDict

from wowlab_core import casc, toc
from wowlab_core.luatokens import string_body, tokenize

__all__ = [
    "DOCS_FOLDER",
    "MAX_DOCS_TOTAL",
    "MAX_DOC_BYTES",
    "ApiDocs",
    "ApiDocsUnavailable",
    "parse_doc",
    "read_api_docs",
]

# The client's own addon that holds the documentation, by its path in the
# archives. Blizzard's name, not a flavor's (L6).
DOCS_FOLDER = "Interface/AddOns/Blizzard_APIDocumentationGenerated"
_TOC_NAME = "Blizzard_APIDocumentationGenerated.toc"
MAX_TOC_BYTES = 1024 * 1024
MAX_DOC_BYTES = 4 * 1024 * 1024  # the largest at 71309 is under 100 KB
MAX_DOCS_TOTAL = 64 * 1024 * 1024  # 3.6 MB at 71309


class ApiDocsUnavailable(Exception):  # noqa: N818 - a state, as casc's FileUnavailable
    """The documentation could not be read from this build: why, in the
    player's words."""


class ApiDocs(BaseModel):
    """What the build's documentation lists: per namespace, the function
    names (sorted), and how much of it was read."""

    model_config = ConfigDict(frozen=True)

    version: str  # the build's version, as `.build.info` gives it
    namespaces: Mapping[str, frozenset[str]]
    files: int  # the documentation files its TOC lists
    unread: tuple[str, ...]  # those not read: not named, not local, too large, or not a table

    @property
    def functions(self) -> int:
        return sum(len(f) for f in self.namespaces.values())


def parse_doc(data: bytes) -> tuple[str, frozenset[str]] | None:
    """A documentation file's namespace and its functions' names, or None
    when its first table has no `Namespace` (a system of global functions, a
    widget's methods, a table of constants). `ValueError` when the file
    holds no table.

    Read from the tokens of the first table literal, by position: the
    system's own `Namespace = "..."`, and each `Name = "..."` of an entry of
    its `Functions` list. Values that are not strings (a default that names
    a constant, such as `Enum.X`) are passed over, never evaluated (L3)."""
    tokens = tokenize(data)
    keys: list[bytes | None] = []  # the key each open `{` was assigned to
    namespace: str | None = None
    names: set[str] = set()
    seen_table = False
    for i, tok in enumerate(tokens):
        if tok.kind == "op" and tok.text == b"{":
            key = None
            if i >= 2 and tokens[i - 1].text == b"=" and tokens[i - 2].kind == "name":
                key = tokens[i - 2].text
            keys.append(key if keys else b"")
            seen_table = True
            continue
        if tok.kind == "op" and tok.text == b"}":
            if keys:
                keys.pop()
                if not keys:
                    break  # the first table is done; the call after it is never read
            continue
        if (
            not keys
            or tok.kind != "name"
            or i + 2 >= len(tokens)
            or tokens[i + 1].text != b"="
            or tokens[i + 2].kind != "string"
        ):
            continue
        value = string_body(tokens[i + 2]).decode("utf-8", errors="replace")
        if len(keys) == 1 and tok.text == b"Namespace":
            namespace = value
        elif len(keys) == 3 and keys[1] == b"Functions" and keys[2] is None and tok.text == b"Name":
            names.add(value)
    if not seen_table:
        raise ValueError("no table")
    if not namespace:
        return None
    return namespace, frozenset(names)


def _read_named(source: casc.CascSource, path: str, limit: int) -> bytes:
    ids = source.root.find_named(path)
    if not ids:
        raise ApiDocsUnavailable(f"the game's files do not name {path}")
    try:
        return bytes(source.read(ids[0], limit=limit))
    except casc.CascError as exc:
        raise ApiDocsUnavailable(f"{path} could not be read ({exc})") from exc


def read_api_docs(source: casc.CascSource) -> ApiDocs:
    """The documentation of the build `source` opened. Raises
    `ApiDocsUnavailable` when its TOC is not named in the archives, not on
    this computer, or lists no file."""
    toc_doc = toc.parse_toc(_read_named(source, f"{DOCS_FOLDER}/{_TOC_NAME}", MAX_TOC_BYTES))
    files = [f.path for f in toc_doc.files if not f.variables]
    if not files:
        raise ApiDocsUnavailable(f"{_TOC_NAME} lists no documentation file")
    namespaces: dict[str, set[str]] = {}
    unread: list[str] = []
    total = 0
    for name in files:
        if total >= MAX_DOCS_TOTAL:
            unread.append(name)
            continue
        try:
            data = _read_named(source, f"{DOCS_FOLDER}/{name.replace(chr(92), '/')}", MAX_DOC_BYTES)
        except ApiDocsUnavailable:
            unread.append(name)
            continue
        total += len(data)
        try:
            parsed = parse_doc(data)
        except ValueError:
            unread.append(name)
            continue
        if parsed is None:
            continue
        namespaces.setdefault(parsed[0], set()).update(parsed[1])
    if len(unread) == len(files):
        raise ApiDocsUnavailable(f"none of the {len(files)} documentation files could be read")
    return ApiDocs(
        version=source.report.index.version,
        namespaces={k: frozenset(v) for k, v in sorted(namespaces.items())},
        files=len(files),
        unread=tuple(unread),
    )
