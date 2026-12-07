"""talentstore: saved talent plans as JSON under the user data directory (docs/LAB_PLAN.md §14.3).

A saved plan is one file, ``<user data>/wowlab/talents/<name>.json``, holding
a ``SavedPlan``: format 1, the build whose tables checked the plan when it was
saved, and the ``talents.Plan``. A plan is data: nothing here reaches the
game, and nothing here reads or writes an install (L1). The directory is
refused, before and after it is created, when it or any folder above it holds
``.build.info`` or ``.flavor.info`` (``lookstore.refuse_install``). Nothing
here checks a plan either; that is ``talents.check``, run by the caller
against the tables of a build it chose (L6).

Names follow the profile rule, as saved looks do: a letter or digit, then
letters, digits, ``.``, ``_`` or ``-``, 64 characters at most, so a name is
always a plain file name. Two names that differ only in case are the same
plan, because the user data directory is case-insensitive on the usual macOS
and Windows volumes.

A save never replaces a plan unless asked to: the file is written under a
temporary name beside the target and then linked into place, which fails if
the name is taken; with ``replace=True`` it is renamed over the old file. On a
filesystem without hard links the link falls back to a check followed by the
rename. Either way the file appears whole or not at all.

Reading is bounded: a file over ``MAX_PLAN_BYTES`` is refused unread, and a
file that does not validate is reported by name, never guessed at.
"""

from __future__ import annotations

import errno
import os
import re
import stat
import uuid
from pathlib import Path
from typing import Literal

import platformdirs
from pydantic import BaseModel, ConfigDict, ValidationError

from wowlab_core.errors import WowlabError
from wowlab_core.lookstore import VersionText, refuse_install
from wowlab_core.snapshot import make_private_dirs
from wowlab_core.talents import Plan

__all__ = [
    "MAX_PLAN_BYTES",
    "TALENTS_FORMAT",
    "DamagedPlan",
    "PlanExistsError",
    "PlanNotFoundError",
    "PlanStore",
    "PlanStoreError",
    "SavedPlan",
    "check_name",
    "default_talents_dir",
]

TALENTS_FORMAT: Literal[1] = 1
MAX_PLAN_BYTES = 1 << 20
_SUFFIX = ".json"
_WHAT = "saved talent plans"
_NAME_RE = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9._-]{0,63}\Z")
# errno values meaning "this filesystem cannot make a hard link"
_NO_HARD_LINKS = frozenset(
    code
    for code in (
        getattr(errno, "EPERM", None),
        getattr(errno, "EOPNOTSUPP", None),
        getattr(errno, "ENOTSUP", None),
        getattr(errno, "EXDEV", None),
        getattr(errno, "EMLINK", None),
    )
    if code is not None
)


class PlanStoreError(WowlabError):
    """A saved plan cannot be read or written."""


class PlanExistsError(PlanStoreError):
    pass


class PlanNotFoundError(PlanStoreError):
    pass


class SavedPlan(BaseModel):
    """One saved talent plan. ``saved_build`` is the full version string whose
    tables checked it when it was saved (also ``plan.build``); a later check
    may use another build. ``recorded_client_build``: for a plan imported from
    a character's lab-addon record, the full version of the client that wrote
    the record, when the record says."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    format: Literal[1] = TALENTS_FORMAT
    saved_build: VersionText
    recorded_client_build: VersionText | None = None
    plan: Plan


class DamagedPlan(BaseModel):
    """A file in the talents directory that is not a saved plan."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    file: str
    error: str


def default_talents_dir() -> Path:
    """``<user data dir>/wowlab/talents``."""
    return platformdirs.user_data_path("wowlab") / "talents"


def check_name(name: str) -> str:
    """A plan name: a letter or digit, then letters, digits, `.`, `_`, `-`; 64 at most."""
    if not _NAME_RE.match(name):
        raise PlanStoreError(
            f"{name!r} is not a plan name (a letter or digit, then letters, digits, "
            "'.', '_' or '-'; 64 characters at most)"
        )
    return name


class PlanStore:
    """The saved talent plans in one directory (default: ``default_talents_dir()``)."""

    def __init__(self, root: Path | None = None) -> None:
        self._root = Path(root) if root is not None else default_talents_dir()

    @property
    def root(self) -> Path:
        return self._root

    def _files(self) -> list[Path]:
        """Every ``*.json`` directly in the directory, by name. No directory: none."""
        if not self._root.exists():
            return []
        refuse_install(self._root, _WHAT)
        if not self._root.is_dir():
            raise PlanStoreError(f"{self._root} is not a directory")
        return sorted(p for p in self._root.iterdir() if p.name.endswith(_SUFFIX))

    def _existing(self, name: str) -> Path | None:
        """The file holding ``name``, compared without case, if any."""
        wanted = f"{name}{_SUFFIX}".casefold()
        for path in self._files():
            if path.name.casefold() == wanted:
                return path
        return None

    def read(self, path: Path) -> SavedPlan:
        """The saved plan in ``path``, a file of this store (see ``locate``)."""
        # Non-blocking, and checked on the open descriptor: a FIFO (or a file
        # swapped for one) is refused instead of blocking the read.
        try:
            fd = os.open(
                path, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
            )
            try:
                st = os.fstat(fd)
                if not stat.S_ISREG(st.st_mode):
                    raise PlanStoreError(f"{path} is not a regular file")
                if st.st_size > MAX_PLAN_BYTES:
                    raise PlanStoreError(
                        f"{path} is {st.st_size} bytes, over the {MAX_PLAN_BYTES}-byte "
                        "limit for a plan"
                    )
                chunks: list[bytes] = []
                total = 0
                while total <= MAX_PLAN_BYTES:
                    chunk = os.read(fd, MAX_PLAN_BYTES + 1 - total)
                    if not chunk:
                        break
                    chunks.append(chunk)
                    total += len(chunk)
                data = b"".join(chunks)
            finally:
                os.close(fd)
        except OSError as exc:
            raise PlanStoreError(f"{path}: {exc.strerror or exc}") from exc
        if len(data) > MAX_PLAN_BYTES:
            raise PlanStoreError(f"{path} is over the {MAX_PLAN_BYTES}-byte limit for a plan")
        try:
            saved = SavedPlan.model_validate_json(data)
        except ValidationError as exc:
            first = exc.errors()[0]
            where = ".".join(str(p) for p in first["loc"]) or "(top level)"
            raise PlanStoreError(
                f"{path} is not a saved talent plan ({exc.error_count()} problem(s); first at "
                f"{where}: {first['msg']})"
            ) from None
        stem = path.name[: -len(_SUFFIX)]
        if saved.plan.name.casefold() != stem.casefold():
            raise PlanStoreError(f"{path} holds a plan named {saved.plan.name!r}, not {stem!r}")
        return saved

    def locate(self, name: str) -> Path:
        """The file holding plan ``name``, compared without case."""
        check_name(name)
        path = self._existing(name)
        if path is None:
            raise PlanNotFoundError(f"no saved talent plan {name!r} in {self._root}")
        return path

    def load(self, name: str) -> SavedPlan:
        return self.read(self.locate(name))

    def entries(self) -> tuple[list[tuple[Path, SavedPlan]], list[DamagedPlan]]:
        """Every saved plan by name with its file, and every ``*.json`` that is not one."""
        found: list[tuple[Path, SavedPlan]] = []
        damaged: list[DamagedPlan] = []
        for path in self._files():
            try:
                found.append((path, self.read(path)))
            except PlanStoreError as exc:
                damaged.append(DamagedPlan(file=path.name, error=str(exc)))
        return found, damaged

    def save(self, saved: SavedPlan, *, replace: bool = False) -> Path:
        """Write ``saved`` as ``<name>.json``; refuse a taken name unless
        ``replace``. A body ``read`` would refuse (over ``MAX_PLAN_BYTES``) is
        refused before anything is created."""
        name = check_name(saved.plan.name)
        body = saved.model_dump_json(indent=2).encode("utf-8") + b"\n"
        if len(body) > MAX_PLAN_BYTES:
            raise PlanStoreError(
                f"plan {name!r} would be {len(body)} bytes, over the {MAX_PLAN_BYTES}-byte "
                "limit for a plan; nothing was saved"
            )
        refuse_install(self._root, _WHAT)
        make_private_dirs(self._root)  # 0700 under the user data directory
        refuse_install(self._root, _WHAT)
        existing = self._existing(name)
        if existing is not None and not replace:
            raise PlanExistsError(
                f"a talent plan named {existing.name[: -len(_SUFFIX)]!r} is already saved "
                f"({existing}); pass --replace to overwrite it"
            )
        # Replacing keeps the name the file already has on a case-insensitive volume.
        final = existing if existing is not None else self._root / f"{name}{_SUFFIX}"
        tmp = self._root / f".{name}.{uuid.uuid4().hex}.tmp"
        try:
            with tmp.open("xb") as handle:
                handle.write(body)
            if replace:
                tmp.replace(final)
            else:
                self._publish_new(tmp, final)
        finally:
            tmp.unlink(missing_ok=True)
        return final

    def _publish_new(self, tmp: Path, final: Path) -> None:
        try:
            final.hardlink_to(tmp)
        except FileExistsError:
            raise PlanExistsError(
                f"a talent plan is already saved as {final}; pass --replace to overwrite it"
            ) from None
        except OSError as exc:
            if exc.errno not in _NO_HARD_LINKS:
                raise
            if final.exists():
                raise PlanExistsError(
                    f"a talent plan is already saved as {final}; pass --replace to overwrite it"
                ) from None
            tmp.replace(final)
