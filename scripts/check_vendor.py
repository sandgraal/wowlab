"""Check the vendored three.js files against their release (ADR-0034, M25-16).

`wowlab ui` serves six three.js files, with the release's LICENSE beside
them, from `lab/core/src/wowlab_core/ui/templates/vendor/three/`, copied
unchanged from the npm tarball of release r185 (0.185.0): its `build/` files
at the top of that folder, its `examples/jsm/` files under `addons/`. This script
downloads that tarball, checks it against the registry's integrity pin, and
checks that each file in it, the pin below and the file in the package are
one and the same, and that the package holds no other file there but
`PROVENANCE.toml`.

Run by hand, never in CI and never from a test (ADR-0012): it makes one
request to registry.npmjs.org. The offline check of the package files
against the same pins is `lab/core/tests/test_ui_viewer.py`.

    python3 scripts/check_vendor.py

Standard library only. Writes nothing. Exit 0 when every file matches, 1
when any does not (one line per file on stderr), 2 on a usage error.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import io
import sys
import tarfile
import urllib.request
from pathlib import Path
from typing import NamedTuple

ROOT = Path(__file__).resolve().parents[1]
VENDOR = ROOT / "lab" / "core" / "src" / "wowlab_core" / "ui" / "templates" / "vendor" / "three"

VERSION = "0.185.0"
TAG = "r185"
TARBALL = "https://registry.npmjs.org/three/-/three-0.185.0.tgz"
# The registry's `dist.integrity` for the tarball.
INTEGRITY = "sha512-+yRrcRO2iZa8uzvNNl0d7cL4huhgKgBvVJ0njcTe8xFqZ6DMAFZdCKDP91SEAuj25bNAj7k1QQdf+srZywVK6w=="
# The one file beside the pinned ones that is the Lab's own.
PROVENANCE = "PROVENANCE.toml"


class Pin(NamedTuple):
    """A file: its path in the package's vendor folder, its path in the
    tarball (under `package/`), its bytes and SHA-256."""

    name: str
    source: str
    size: int
    sha256: str


PINS: tuple[Pin, ...] = (
    Pin(
        "LICENSE",
        "LICENSE",
        1081,
        "8b378ebe60e2fe500158cb0ac71cb5e8b7d92953c2abcc63a0eb90499653b5bc",
    ),
    Pin(
        "three.core.min.js",
        "build/three.core.min.js",
        385390,
        "0e9dd2793e01d0d9eb4f2ab00b4ffcdd4488275ebebee5c31fa8d347bc29f0bf",
    ),
    Pin(
        "three.module.min.js",
        "build/three.module.min.js",
        365552,
        "86bcee248b64f44bcfc23c331ae74619061957d59cab040171dcb6fb5900beb6",
    ),
    Pin(
        "addons/loaders/GLTFLoader.js",
        "examples/jsm/loaders/GLTFLoader.js",
        114959,
        "97642d720f16cc9a0c9844934198e4d0c023bea8e89576d0f7545d03b2d103d2",
    ),
    Pin(
        "addons/controls/OrbitControls.js",
        "examples/jsm/controls/OrbitControls.js",
        40504,
        "faabb4e8dfd9235ee4a9fd7c9a3d75f90f1689dbd4944bd6fd32117dacec5f93",
    ),
    Pin(
        "addons/utils/BufferGeometryUtils.js",
        "examples/jsm/utils/BufferGeometryUtils.js",
        37621,
        "5c552223a9309883743b80538d6e9cdb45e3227f30d3ec56fb2c39b46e78d595",
    ),
    Pin(
        "addons/utils/SkeletonUtils.js",
        "examples/jsm/utils/SkeletonUtils.js",
        11535,
        "b1632a703206c3d830de9fcbe515696770d04b71a15ee6b50afa6d2c3298c86f",
    ),
)


def integrity_of(data: bytes) -> str:
    return "sha512-" + base64.b64encode(hashlib.sha512(data).digest()).decode("ascii")


def check(pin: Pin, released: bytes | None, packaged: bytes | None) -> list[str]:
    """Why `pin` does not hold: the release's bytes against the pin, and the
    package's file against the release's bytes."""
    problems = []
    if released is None:
        problems.append("the release has no such file")
    else:
        digest = hashlib.sha256(released).hexdigest()
        if len(released) != pin.size or digest != pin.sha256:
            problems.append(f"the release holds {len(released)} bytes, SHA-256 {digest}")
    if packaged is None:
        problems.append("the package has no such file")
    elif released is not None and packaged != released:
        problems.append("the package's file differs from the release")
    return problems


def released_files(tarball: bytes) -> dict[str, bytes]:
    """The pinned members of the tarball (under its `package/` folder), by
    the path each has in the package; a member that is not a regular file is left out."""
    found: dict[str, bytes] = {}
    wanted = {"package/" + pin.source: pin.name for pin in PINS}
    with tarfile.open(fileobj=io.BytesIO(tarball), mode="r:gz") as tar:
        for member in tar.getmembers():
            name = wanted.get(member.name)
            if name is None or not member.isfile():
                continue
            handle = tar.extractfile(member)
            if handle is not None:
                found[name] = handle.read()
    return found


def packaged_files() -> list[str]:
    """Every file under the package's vendor folder, by its path there."""
    if not VENDOR.is_dir():
        return []
    return sorted(p.relative_to(VENDOR).as_posix() for p in VENDOR.rglob("*") if p.is_file())


def main(argv: list[str] | None = None) -> int:
    argparse.ArgumentParser(description=__doc__.split("\n", 1)[0]).parse_args(argv)
    try:
        with urllib.request.urlopen(TARBALL, timeout=120) as reply:
            tarball: bytes = reply.read()
    except OSError as err:
        print(f"{TARBALL}: download failed: {err}", file=sys.stderr)
        return 1
    if integrity_of(tarball) != INTEGRITY:
        print(f"{TARBALL}: integrity is {integrity_of(tarball)}", file=sys.stderr)
        return 1
    released = released_files(tarball)
    failed = 0
    for pin in PINS:
        path = VENDOR / pin.name
        packaged = path.read_bytes() if path.is_file() else None
        if problems := check(pin, released.get(pin.name), packaged):
            print(f"{pin.name}: {'; '.join(problems)}", file=sys.stderr)
            failed += 1
        else:
            print(f"{pin.name}: ok ({pin.size} bytes)")
    pinned = {pin.name for pin in PINS} | {PROVENANCE}
    extra = [name for name in packaged_files() if name not in pinned]
    for name in extra:
        print(f"{name}: in the package but not pinned", file=sys.stderr)
    return 1 if failed or extra else 0


if __name__ == "__main__":
    sys.exit(main())
