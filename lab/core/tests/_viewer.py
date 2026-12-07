"""What the model viewer (M25-16, ADR-0034) adds to the page shell, for the
suites that read the shell's CSP or its `<script` tags whole.

The import map and the served three.js files are graded in
`test_ui_viewer.py`; this module only says, from the template's constants
and the package's files, what the other suites should now expect, so none of
them imports a test module that imports it back.
"""

from __future__ import annotations

import base64
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
VENDOR = ROOT / "lab" / "core" / "src" / "wowlab_core" / "ui" / "templates" / "vendor" / "three"
PREFIX = "/vendor/three/"
# The served files, in the library's order (the module build first).
SERVED = (
    "three.module.min.js",
    "three.core.min.js",
    "addons/loaders/GLTFLoader.js",
    "addons/controls/OrbitControls.js",
    "addons/utils/BufferGeometryUtils.js",
    "addons/utils/SkeletonUtils.js",
)
# The one import map, in the shell's head: the only `<script` there but the
# page's own.
IMPORT_MAP_TAG = '<script type="importmap">'


def sri(data: bytes) -> str:
    """Subresource-integrity metadata: `sha256-` and the base64 digest."""
    return "sha256-" + base64.b64encode(hashlib.sha256(data).digest()).decode()


def import_map() -> str:
    """The import map's text as the shell carries it."""
    return json.dumps(
        {
            "imports": {
                "three": PREFIX + "three.module.min.js",
                "three/addons/": PREFIX + "addons/",
            },
            "integrity": {PREFIX + name: sri((VENDOR / name).read_bytes()) for name in SERVED},
        },
        ensure_ascii=True,
    )


def viewer_script_sources() -> list[str]:
    """What the viewer adds to the shell's `script-src`, after the page's own
    script and the looks page's: the import map's hash, then each served
    file's."""
    return [
        "'" + sri(import_map().encode("utf-8")) + "'",
        *("'" + sri((VENDOR / name).read_bytes()) + "'" for name in SERVED),
    ]
