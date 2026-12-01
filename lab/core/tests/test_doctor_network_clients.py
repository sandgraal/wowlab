"""`doctor`'s game-data client names the other network clients (M24-04).

`_cmd_doctor._open_gamedata`'s docstring still called `bnet` the only other
network client after `artsgdb` (SteamGridDB, M23) joined it. Reads the
package's source only.
"""

from __future__ import annotations

import ast
from pathlib import Path

from wowlab_core.cli import _cmd_doctor

PACKAGE = Path(_cmd_doctor.__file__).resolve().parents[1]


def _network_modules() -> set[str]:
    """The package's top-level modules that import an HTTP client: `httpx`
    or the package's own `httpsget` (the transport, not a client itself)."""
    found: set[str] = set()
    for path in PACKAGE.glob("*.py"):
        if path.stem == "httpsget":
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names: list[str] = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or "", *(a.name for a in node.names)]
            if any(n in ("httpx", "httpsget", "wowlab_core.httpsget") for n in names):
                found.add(path.stem)
    return found


def test_the_doctor_docstring_names_every_other_network_client() -> None:
    clients = _network_modules()
    assert {"gamedata", "bnet", "artsgdb"} <= clients, clients
    doc = _cmd_doctor._open_gamedata.__doc__ or ""
    assert "only other network client" not in doc
    for name in clients - {"gamedata"}:
        assert f"`{name}`" in doc, name
