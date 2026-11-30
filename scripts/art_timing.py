"""Timings for the art wave's budgets (M23-14; the plan's "Budgets" in
`docs/handoffs/M23-art-proposal.md`, ADR-0041).

    python scripts/art_timing.py route                 # constructed store, no install
    python scripts/art_timing.py fill --root <install> [--tables-from <gamedata dir>]
                                      [--fetch-tables] [--character NAME ...]

Run by hand; never in CI and never from a test (ADR-0012). Every run works in
a fresh temporary directory outside the repository and outside any install:
HOME and the per-user folder variables point into it (as the tests'
`redirect_user_dirs` does), so the real art store, game-data cache, CASC
cache and SteamGridDB key are neither read nor written. Exit 0 when every
budget holds, 1 when one does not, 2 on a usage error or a refusal.

`route`: the `/api/art/<sha256>.<ext>` route answering from the cache, its
target under 20 ms at p95. A constructed store (labelled so: L8's allowance
for wowlab's own files) holds `--icons` 128 x 128 PNGs and `--large`
1920 x 620 PNGs of noise, which do not compress, so each large one is about
4.8 MB, larger than a SteamGridDB hero or a trimmed loading screen. A real
`wowlab ui` server (`ui.make_server`) serves them on 127.0.0.1; each request
is a new connection, as an `<img>` may open one, and is timed from connect to
the last body byte. The p50, p95 and maximum are printed per size and over
all.

`fill`: `wowlab art fill` at art level `install` for each character, as a
`python -m wowlab_core` child with `--root`, wall-clock, so the interpreter's
start is included (its cost alone, `wowlab --version`, is printed beside it).
Three passes per character, in a store that starts empty:

1. **cold**: nothing cached, not even the install's CASC index (the first
   character only; later characters find the index the first one built, and
   the faction and logo art it stored);
2. **cold art, warm index**: `wowlab art clear` first, so every picture is
   read and decoded again;
3. **warm**: the same command again; nothing is left to read.

Targets: cold at most 10 s per character; warm "free" (reported against the
interpreter's start). The SteamGridDB half of a cold fill needs the player's
key and is not measured here (M23-16 records its replies).

The install is opened read-only (L1). The script refuses to start while a
game client runs (`pgrep -x` for each name in
`wowlab_core.process.KNOWN_CLIENT_NAMES`). The fill needs the game tables of
the client's build in the sandbox's game-data cache: `--tables-from` copies
them from a game-data folder (`<user data>/wowlab/gamedata`, read only), and
`--fetch-tables` downloads any still missing from wago.tools, one request
per table (seven at most; do not loop it).

POSIX only. Standard library only, plus the `wowlab_core` the interpreter
running this script can import.
"""

from __future__ import annotations

import argparse
import http.client
import json
import os
import shutil
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any

ROUTE_P95_LIMIT_MS = 20.0
COLD_FILL_LIMIT_S = 10.0
# The tables `artinstall` reads (test_artinstall_live.py's list).
TABLES = (
    "ChrClasses",
    "ChrSpecialization",
    "ChrRaces",
    "UiTextureAtlas",
    "UiTextureAtlasMember",
    "LoadingScreens",
    "FactionGroup",
)
_FOLDER_VARIABLES = (
    "APPDATA",
    "LOCALAPPDATA",
    "XDG_DATA_HOME",
    "XDG_CONFIG_HOME",
    "XDG_CACHE_HOME",
)
_WINDOWS_OVERRIDES = {
    "APPDATA": "WIN_PD_OVERRIDE_APPDATA",
    "LOCALAPPDATA": "WIN_PD_OVERRIDE_LOCAL_APPDATA",
}


def sandbox_env(home: Path) -> dict[str, str]:
    """The environment with every per-user folder inside `home`."""
    env = dict(os.environ)
    env.pop("WOWLAB_WOW_ROOT", None)
    for name in ("HOME", "USERPROFILE"):
        env[name] = str(home)
    for name in _FOLDER_VARIABLES:
        env[name] = str(home / name.lower())
    for plain, override in _WINDOWS_OVERRIDES.items():
        env[override] = str(home / plain.lower())
    return env


@contextmanager
def sandbox() -> Iterator[Path]:
    top = Path(tempfile.mkdtemp(prefix="wowlab-art-timing-"))
    try:
        home = top / "home"
        home.mkdir()
        yield home
    finally:
        shutil.rmtree(top, ignore_errors=True)


def percentile(values: Sequence[float], p: float) -> float:
    """The nearest-rank percentile (`p` in 0..100)."""
    ordered = sorted(values)
    rank = max(1, round(p / 100 * len(ordered) + 0.4999))
    return ordered[min(rank, len(ordered)) - 1]


# ─── route ───────────────────────────────────────────────────────────────────


def _noise_png(width: int, height: int) -> bytes:
    """A constructed PNG of random pixels: it does not compress, so its size
    is the picture's raw size, an upper bound for a real one."""
    from wowlab_core import png

    return png.encode(width, height, os.urandom(width * height * 4), level=1)


def _get(port: int, path: str) -> tuple[int, int, float]:
    began = time.perf_counter()
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    try:
        conn.putrequest("GET", path, skip_host=True, skip_accept_encoding=True)
        conn.putheader("Host", f"127.0.0.1:{port}")
        conn.endheaders()
        response = conn.getresponse()
        body = response.read()
    finally:
        conn.close()
    return response.status, len(body), (time.perf_counter() - began) * 1000


def run_route(icons: int, large: int, requests: int) -> bool:
    with sandbox() as home:
        os.environ.update(sandbox_env(home))
        os.environ.pop("WOWLAB_WOW_ROOT", None)
        from wowlab_core import imagesniff, ui
        from wowlab_core.artstore import ArtStore

        store = ArtStore()
        assert home in store.root.parents, store.root
        paths: dict[str, list[str]] = {"icon": [], "large": []}
        for kind, count, size in (("icon", icons, (128, 128)), ("large", large, (1920, 620))):
            for i in range(count):
                data = _noise_png(*size)
                sniffed = imagesniff.sniff(data)
                assert isinstance(sniffed, imagesniff.Sniffed), sniffed
                stored = store.put(data, sniffed, source="steamgriddb", asset_id=f"{kind}{i}")
                paths[kind].append(f"/api/art/{stored.entry.file_name}")
        total = sum(e.bytes for e in store.index().images)
        print(
            f"store (constructed): {icons} icons of 128 x 128 and {large} pictures of "
            f"1920 x 620, {len(store.index().images)} images, {total / 1e6:.1f} MB"
        )
        server = ui.make_server()
        thread = threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True)
        thread.start()
        port = int(server.server_address[1])
        times: dict[str, list[float]] = {"icon": [], "large": []}
        try:
            for found in paths.values():
                for path in found[:3]:  # warm the interpreter's paths
                    _get(port, path)
            order = [(k, p) for k, ps in paths.items() for p in ps]
            for n in range(requests):
                kind, path = order[n % len(order)]
                status, size, ms = _get(port, path)
                if status != 200 or size == 0:
                    print(f"error: {path} answered {status} with {size} bytes")
                    return False
                times[kind].append(ms)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(10)
    everything = times["icon"] + times["large"]
    for label, values in (*times.items(), ("all", everything)):
        if values:
            print(
                f"route {label:5}: {len(values):4} requests  p50 {statistics.median(values):6.2f} ms"
                f"  p95 {percentile(values, 95):6.2f} ms  max {max(values):6.2f} ms"
            )
    p95 = percentile(everything, 95)
    ok = p95 < ROUTE_P95_LIMIT_MS
    print(
        f"route p95 {p95:.2f} ms against {ROUTE_P95_LIMIT_MS:.0f} ms: {'holds' if ok else 'MISSED'}"
    )
    return ok


# ─── fill ────────────────────────────────────────────────────────────────────


def client_running() -> list[str]:
    from wowlab_core.process import KNOWN_CLIENT_NAMES

    found = []
    for name in KNOWN_CLIENT_NAMES:
        done = subprocess.run(["pgrep", "-x", name], capture_output=True, text=True, check=False)
        if done.returncode == 0:
            found.append(name)
    return found


def _wowlab(env: dict[str, str], *args: str) -> tuple[float, subprocess.CompletedProcess[str]]:
    began = time.perf_counter()
    done = subprocess.run(
        [sys.executable, "-P", "-m", "wowlab_core", *args],
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
        timeout=600,
    )
    return time.perf_counter() - began, done


def _json(done: subprocess.CompletedProcess[str], what: str) -> Any:
    if done.returncode != 0:
        raise SystemExit(f"{what} failed ({done.returncode}): {done.stderr.strip()[-2000:]}")
    return json.loads(done.stdout)


def _versions(root: Path) -> list[str]:
    from wowlab_core.install import discover

    return sorted({f.version for f in discover(root).flavors if f.version})


def _stage_tables(
    env: dict[str, str], versions: Sequence[str], source: Path | None, fetch: bool
) -> list[str]:
    """Copy (or fetch) the tables `artinstall` reads into the sandbox's
    game-data cache; the names still missing after."""
    from wowlab_core.gamedata import GameData, WagoSource, default_cache_dir

    # This process resolves the same folder the children will.
    os.environ.update(env)
    os.environ.pop("WOWLAB_WOW_ROOT", None)
    cache = default_cache_dir()
    assert Path(env["HOME"]) in cache.parents, cache
    missing = []
    for version in versions:
        for name in TABLES:
            target = cache / "tables" / version
            have = target / f"{name}.csv"
            if source is not None and not have.exists():
                found = source / "tables" / version / f"{name}.csv"
                if found.is_file():
                    target.mkdir(parents=True, exist_ok=True)
                    for suffix in (".csv", ".csv.json"):
                        if (found.parent / f"{name}{suffix}").is_file():
                            shutil.copyfile(
                                found.parent / f"{name}{suffix}", target / f"{name}{suffix}"
                            )
            if not have.exists():
                missing.append(f"{version}/{name}")
    if missing and fetch:
        with WagoSource(max_attempts=2) as wago:
            data = GameData(wago, cache_dir=cache)
            for item in missing:
                version, name = item.split("/")
                data.table(name, version)
        missing = [m for m in missing if not (cache / "tables" / m).with_suffix(".csv").exists()]
    return missing


def run_fill(root: Path, tables_from: Path | None, fetch: bool, characters: Sequence[str]) -> bool:
    running = client_running()
    if running:
        print(f"refused: the game client is running ({', '.join(running)}); close it first")
        raise SystemExit(2)
    print(f"client closed: pgrep -x finds none of the client names; install {root} (read only)")
    with sandbox() as home:
        env = sandbox_env(home)
        missing = _stage_tables(env, _versions(root), tables_from, fetch)
        if missing:
            print(f"note: no game table for {', '.join(missing)} (--fetch-tables gets them)")
        start_s, _ = _wowlab(env, "--version")
        start_s = min(start_s, *(_wowlab(env, "--version")[0] for _ in range(2)))
        print(f"interpreter start (wowlab --version, best of 3): {start_s:.2f} s")
        _json(_wowlab(env, "art", "level", "install", "--json")[1], "art level install")
        shown = _json(
            _wowlab(env, "art", "show", "--all", "--root", str(root), "--json")[1], "art show"
        )
        names = list(characters) or [
            c["character"] for c in shown["characters"] if not c.get("error")
        ]
        if not names:
            print("no character with a lab-addon record was found")
            raise SystemExit(2)
        ok = True
        for n, name in enumerate(names):
            fill = ("art", "fill", "--root", str(root), "--character", name, "--json")
            cold_s, done = _wowlab(env, *fill)
            report = _json(done, f"art fill {name}")
            added = sum(len(o.get("added") or []) for o in report["asked"])
            states = ", ".join(f"{o['slot']} {o['state']}" for o in report["asked"]) or "none"
            _json(_wowlab(env, "art", "clear", "--json")[1], "art clear")
            art_cold_s, done = _wowlab(env, *fill)
            _json(done, f"art fill {name} after clear")
            warm_s, done = _wowlab(env, *fill)
            warm = _json(done, f"art fill {name} warm")
            warm_asked = [o for o in warm["asked"] if o.get("added")]
            first = "cold (no CASC index)" if n == 0 else "cold (index built)"
            print(
                f"{name}: {first} {cold_s:.2f} s, {added} picture(s) added;"
                f" cold art, warm index {art_cold_s:.2f} s; warm {warm_s:.2f} s"
                f" ({warm_s - start_s:+.2f} s over the interpreter's start,"
                f" {len(warm_asked)} slot(s) added anything)"
            )
            print(f"  asked when cold: {states}")
            if max(cold_s, art_cold_s) > COLD_FILL_LIMIT_S or warm_asked:
                ok = False
    print(
        f"fill: cold at most {COLD_FILL_LIMIT_S:.0f} s per character, warm adds nothing: {'holds' if ok else 'MISSED'}"
    )
    return ok


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="what", required=True)
    route = sub.add_parser("route", help="time the art route from a constructed store")
    route.add_argument("--icons", type=int, default=40)
    route.add_argument("--large", type=int, default=10)
    route.add_argument("--requests", type=int, default=1000)
    fill = sub.add_parser("fill", help="time art fill from the install, cold and warm")
    fill.add_argument("--root", type=Path, required=True)
    fill.add_argument("--tables-from", type=Path)
    fill.add_argument("--fetch-tables", action="store_true")
    fill.add_argument("--character", action="append", default=[])
    args = parser.parse_args(argv)
    if args.what == "route":
        if args.icons < 1 or args.large < 0 or args.requests < 1:
            parser.error("--icons and --requests must be at least 1, --large at least 0")
        return 0 if run_route(args.icons, args.large, args.requests) else 1
    if not args.root.is_dir():
        parser.error(f"{args.root} is not a folder")
    return 0 if run_fill(args.root, args.tables_from, args.fetch_tables, args.character) else 1


if __name__ == "__main__":
    sys.exit(main())
