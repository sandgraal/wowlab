"""ui: the `wowlab ui` server, a local UI over the CLI (ADR-0029, §15.6, M13-24).

One `http.server.ThreadingHTTPServer`, bound to `127.0.0.1` on a port the
OS picks, serving one page shell and four JSON endpoints for as long as
`wowlab ui` runs. It runs CLI commands as subprocesses of the same `wowlab`,
with `--json`, and writes nothing itself: no file, no log line.

Every request is checked, in this order, before anything else is done with
it (a POST body included):
- `Host` is exactly `127.0.0.1:<port>` or `localhost:<port>`;
- an `Origin`, when present, is exactly `http://` plus that `Host`;
- but for `GET` and `HEAD` of `/` or of the tab icon `/favicon.svg`
  (`templates/favicon.svg`, M18-11), each with no query, of an art
  image `/api/art/<sha256>.<png|jpg|webp>` (M23-09), and of a linked
  site's icon `/site-icon/<site>.<png|ico>` (M25-05), it carries the
  session:
  the session key (`secrets.token_urlsafe(32)`) in the header
  `X-Wowlab-Session`, or in the query parameter `token`; a `token` that is
  given decides, right or wrong.
`/` with no query is the page shell as template text, which holds no key,
so a reload and a second tab get the page; the page then sends the key it
kept. The link `wowlab ui` opens holds a boot key (`/?boot=<key>`, another
`secrets.token_urlsafe(32)`), which opens only the shell, and only when it
is the whole query. The shell served for it, and no other response, holds
the session key, in `<meta id="wowlab-session" content="...">`; `page.js`
reads it, removes the element, takes the query out of the address bar with
`history.replaceState` before its first request, and keeps the key in
`localStorage`, which is per origin, the port included, so another server
on this machine never sees it, unlike a cookie (M16-113, which replaced
M16-42's one-time boot key). Every request the page makes carries the key in
`X-Wowlab-Session`; another site's page cannot send that header without a
CORS preflight, and no preflight is answered with CORS. The boot key is not
spent: the link keeps working until the server stops. Every key lives in
this process's memory only, so a new `wowlab ui` makes new ones and the old
link and key open nothing. No key is in a log, the URL `wowlab ui` opens
but for the boot key, or a child's argv or environment. `GET /` with a
`boot` query that is not the boot key (a wrong link, or one of an earlier
server) answers 403 with the fixed sentence `_NO_SESSION` as plain text, so
the player reads words, not JSON.
A refusal answers 403 `{"error": "host" | "origin" | "token"}`. Every
response, refusals and errors included, carries the same
Content-Security-Policy, which allows the server itself, the page's own
inline script and style by hash, its import map and the six vendored
three.js files by hash (ADR-0034, below), and `data:` fonts named by the
page's own hashed code (`font-src data:`, ADR-0035), pictures from exactly
two hosts, Wowhead's icon CDN and Blizzard's render host (`img-src` only, ADR-0040
(1), M22-10: the player's browser fetches them, the server never does),
`blob:` in `connect-src` and `img-src` for the textures inside the
paperdoll's model (M25-43, below), and nothing else, and no CORS header. The page shell is template text in this package (`templates/`),
assembled into one document: a `<script src>` would be a request without the
token. Its style has two parts that are not template text, both after
`page.css`: the rules that draw an item name in its quality colour, made
from the shipped `gear_slots.toml` and the companion's quality colours
(the Character tab, M14-08 and M18-05), so neither
the script nor the stylesheet holds a colour table; and one `@font-face` per
pinned font file in `templates/fonts/` (M16-51), its bytes as a base64
`data:` URL, since a font URL would be a request without the token.

`GET /api/commands` lists the leaves of the Click tree read at start, with
the home folder and path separator so the page can show home as `~`. `POST
/api/run` runs one leaf. Its argv is built only from the parameters the leaf
declares: options as `--name=value`, so a value is never read as an option,
arguments after `--`, flags given or not, never through a shell. Refused
(403 `excluded`, ADR-0029 amendment and owner rulings of 2026-10-15): a leaf
that declares `--yes` (read from the tree) whose plan run has none of the
three shapes below (none on 2026-10-19), `ui` itself, `log tail` with
`follow` (a run must end), `looks page` with `out` (it can create a file
anywhere outside an install), `char proposal` with `file` (from the
UI the page reads a dropped proposal itself and passes its text as the
command's argument, as `share show` takes a pasted string; M25-20; no body
reaches the command's standard input), `binds coach` and `macros fix` with
`apply` (no proposal file is read from the UI: the Keybinds tab passes the
proposal it built as `--proposal` text, through the confirm step below,
M25-19), `casc cat` with `out` in either form, a path
or `-` for its output (from the UI an extracted file goes only to its
default place under the user data directory; §17.1, M15-06), `char
sim-export` and `char simc` with `out` (from the UI the export and the
SimulationCraft profile are shown to copy, M21-08, M25-36),
`share show`, `share diff` and `share save` with `file` (from the UI a share
string is pasted, never read from a file; M22-19), `snap
export` (it creates one), `snap rm` (the owner's ruling of 2026-11-19
offers it on the command line only, §20.8 decision 9; M19-09), `blizzard
login` (the API client's secret is typed, hidden, in a terminal, never into
the page; M22-11) and `blizzard logout` (it removes the client with no
confirm step; M22-11). `sv dump` always runs with `--install-only`
(`_FORCED_FLAGS`), which refuses a file whose real path is not in the
install wowlab finds by itself, and a `root` naming another install, before
reading it, so a refusal quotes no byte of it (M16-42).

The looks page (M14-04, ADR-0029 "embedded", §16.3). `GET /api/looks-page`
answers `{"page": <text>}`: the file `looks page` writes by default,
`lookspage.default_page_path()` under the user data directory's `pages/`.
The server builds that path itself; a request's query holds nothing but
the token, if anything (400 `bad_request` for any other query field), so no
request names a file. It is read only, never through a link, and only when it begins as
every page `lookspage` writes begins (`_looks_page_body`). The page puts the
text in an `iframe` with `sandbox="allow-scripts"` (no `allow-same-origin`)
and `srcdoc`. A `srcdoc` document runs under this server's CSP, so the
shell's `script-src` and `style-src` also name the hashes of
`lookspage._SCRIPT` and `lookspage._STYLE`, computed from those templates at
start; nothing else is added, and `frame-ancestors 'none'` stays on every
response. The page's own meta CSP still applies inside the frame.
Two residuals are known and accepted for review (M14-04): a file planted as
`pages/looks.html` could carry the shell's own `page.js`, whose hash the CSP
also names, and run it in the frame's opaque origin, where it has no token
and every request it makes carries `Origin: null` and is refused; and a
`srcdoc` frame takes its base URL from the page that holds it, so inside the
frame `document.baseURI` is the page's URL, which neither script the frame
may run (`lookspage._SCRIPT`, `page.js`) reads, as `test_ui_looks.py`
checks; since M16-42 that URL is `/`, the query taken out before the frame
exists, and the URL `wowlab ui` opens never holds the session key.

The Live view (M22-05). `GET /api/live` answers one poll of a watcher
(`live.Watcher`) that this server holds in memory: the newest modification
time of the SavedVariables of the install wowlab finds by itself (as the CLI
finds it with no `--root`), and the newest combat log's name, size and the
zone and arena lines added since the last poll (at most
`live.WATCH_TAIL_BYTES` read). Its query holds the token and at most one
`flavor`, which must be the exact name of one of that install's flavor
folders (400 `bad_request` for anything else), so no request names a file.
It is read in this process, never through a run, opens the install
read-only and writes nothing; its cost is in the body (`cost_us`). The page
asks it every `live.POLL_SECONDS` while the Live view is shown, and runs
`live recap` through `/api/run` only when the answer changed.

The art route (ADR-0041 (4), M23-09). `GET` and `HEAD` of
`/api/art/<sha256>.<png|jpg|webp>`, the hash in lower-case hex, answer one
image of the art store (`artstore`, under the user data directory) and need
no session key, as the tab icon needs none: an `<img>` cannot send
`X-Wowlab-Session`, and a key in an image address would be a key in a URL
the page builds. The Host and Origin checks stand, and every response's
`Cross-Origin-Resource-Policy: same-origin` keeps another site from
embedding it. The request is the path and nothing else: any query, even an
empty one or one holding the key, and any fragment answer 400
`bad_request`. The image is read only through `ArtStore.read_image`, which
reads only a regular file in the store that is the one it checked, has no
other hard link and hashes to its name; the server makes no network call.
Its `Content-Type` is the kind the index recorded when the image was
sniffed, never the extension or the bytes (with `X-Content-Type-Options:
nosniff`, as on every response); an extension that is not the recorded
kind's answers 404. An image the index does not list, a file that is gone
(during a repair too), damaged, a link, a folder or a file with another hard
link, and a store the server cannot read all answer 404 `not_found`, which
names no path.

The upload route (ADR-0046, M25-04). `POST /api/art/add` is the one write
route that passes a body to a command, and the only route that reads a
body other than `/api/run`'s JSON. It needs the session key and passes the
Host and Origin checks like any other request, before its body is read.
The body, at most `MAX_ART_ADD_BYTES` (6 MiB; 413 `too_large` past it, with
nothing read), is the picture, and the query (`_art_add_params`) holds only
`slot`, one of the art store's slots, and the `character`, `account` and
`flavor` the art picker names, each at most once, plus the token if it is
sent there; anything else answers 400 `bad_request` and runs nothing. The
server runs `wowlab art add --slot=... [--character=...] --json -- -` as
any other leaf runs (`_build`, the run slots, timeout and output cap), with
the body written to the run's standard input by a thread of its own; the
command does the sniffing, the store and the pin. `art add` itself is
excluded from `/api/run`, where its FILE could name any file on this
machine.

The site icons (ADR-0045 (2), M25-05). `GET` and `HEAD` of
`/site-icon/<site>.<png|ico>` answer one of the linked sites' favicons
shipped in `site_icons/` (provenance in its `icons.toml`, licence words in
its `NOTICE`), with no session key, as the art route: the character page's
buttons show them in `<img>`s. `<site>` must be a key of
`link_sites.toml`'s [sites] that `icons.toml` gives a file, and the
extension that file's; anything else is 404 `not_found`. The request is the
path and nothing else (any query or fragment is 400 `bad_request`); the
server reads only that packaged file, makes no network call, and sends the
type `icons.toml` fixes. The Host and Origin checks and
`Cross-Origin-Resource-Policy: same-origin` stand, and `img-src 'self'`
already covers it, so the CSP is unchanged. `/api/commands` gives the page
each shipped icon's path (`site_icons`).

The model viewer's library (ADR-0034, M25-16). `GET` and `HEAD` of
`/vendor/three/<file>` answer one of six three.js files shipped unchanged in
`templates/vendor/three/` (`_VENDOR_FILES`; provenance and pins in its
`PROVENANCE.toml`), as `text/javascript`, with no session key, as the art
route: a module import cannot send `X-Wowlab-Session`. Any other path there
is 404, and any query or fragment 400 `bad_request`; the Host and Origin
checks and `Cross-Origin-Resource-Policy: same-origin` stand. The shell
carries one import map (`<script type="importmap">`) that names `three` and
`three/addons/` and gives each file's SHA-256 as its integrity, and the
CSP's `script-src` adds the import map's hash and those six hashes and
nothing else, so a file whose bytes differ does not run. The page imports
the library only when its `<wowlab-model>` element is given a model, never
at first paint.

The paperdoll's model (M25-43, ADR-0034 (3) and its amendments of
2026-12-07). `GET` and `HEAD` of `/api/char-model` need the session key, as
every other route does: the page reads the bytes with `fetch` and gives
them to its `<wowlab-model>`. The query holds the token and exactly one
each of `account`, `realm` and `character`, the character's folder names,
and at most one `flavor`, a flavor folder's exact name; anything else is
400 `bad_request`. The server builds the path itself, as `char model`
does: the install it finds by itself, that flavor's product and version
(`cascfiles.character_path`, which checks each name as a safe folder name),
so a model of another build is never served (L5); the character's folder
must be in the install; the file is opened only through
`cascfiles.open_character` (the checks `char model` makes before it writes
there, no link followed, a regular file with one link, at most
`MAX_CHAR_MODEL_BYTES`, a glTF 2.0 header whose length is its size) and
copied to the socket a MiB at a time as `model/gltf-binary`, never held
whole (HEAD reads only its header). `GET /api/char-model-facts`, with the
same query and checks, answers the facts file `char model` writes beside
the model (`<character>.json`, its `CharModelFacts`: the record's save
time, the stand-in look and the sentences on likeness, pose and sheathed
items), at most `_MAX_CHAR_FACTS_BYTES`, only when it is one JSON object;
the page shows one caveat from it with the model. No model or facts, or
one that fails a check, is 404 `not_found`, which names no path, and the
page shows the banner's art. The
model is made only by a run of `char model` (with `out` refused, below),
which the page starts on the player's click. The CSP's `connect-src` and
`img-src` gain `blob:`, and nothing else does: the loader reads the
textures inside the `.glb` through `blob:` addresses the browser makes for
bytes it already holds (ADR-0034's amendment, "Yes, allow blob:").

The confirm step (ADR-0029 "Writes", §16.1, M14-02, M14-03). A leaf that
declares `--yes` is never run with `--yes` from a form: its `yes` (and
`dry_run`, and for the declined shape `expect`) parameter is the server's,
not the page's. A request with no `confirm` makes the *plan run*, whose
shape the server reads from what the leaf declares, never from a list: a
leaf that declares `--dry-run` (`snap gc`, `snap restore`, `profile apply`,
`addon install`, `addon remove`) runs with `--dry-run --json`, and its
marker is a JSON report with `dry_run: true`, exit 0; `doctor` runs with
`--json`, and its marker is `first_run.outcome == "not_asked"` with
`first_run.chosen` set, exit 0; a leaf with no `--dry-run` that declares
`--expect` and whose pin fields the CLI exports in `cli.EXPECT_FIELDS`
(`undo`, `sv merge`: the *declined* shape) runs with `--json` alone, and its
marker is exit 1 with stderr's last line exactly `cli.CONFIRM_DECLINED`
(`_confirm` got no answer on the closed stdin) and stdout one JSON report
whose pin fields each hold a well-formed value. Only a whole run with its shape's
marker gets a one-time token (`secrets`), bound here to the exact argv it
confirms, spent on first use and kept only in memory. A request carrying
`confirm: <token>` spends it, rebuilds the plan argv from its own `command`
and `params`, and runs the bound confirmed argv only when the two plan argvs
are equal: the plan argv with `--dry-run` taken out and `--yes` added as its
own element after `--json` (and before any `--`, so it is never read as an
argument), and for the declined shape `--expect=<pin>` after it, with the
pin read here from the plan's own report (its pin fields joined by `:`):
`undo` is refused (exit 3) if another record was journaled after the plan,
`sv merge` if its target file changed or the bytes it would write are not
the ones the plan would have written (M13-74). The dry-run shape carries no
pin: its confirmed run applies what is there at confirm time, after the
pre-write snapshot. An unknown, spent or mismatched token answers 403
`confirm` and runs nothing. A confirmed run's result names the journal
record its report names, with the `wowlab undo` hint, and a confirmed run
killed at its limit says what to do (`_KILLED_NOTE`, or
`_KILLED_STORE_NOTE` for `snap gc` and `doctor`, or `_KILLED_CREWDB_NOTE`
for a held `crew sync`, M22-07). The server writes
nothing itself: the confirmed run is the CLI's, and every change it causes
is the CLI's (L2).

How the step is presented is read here too, never in the page (§14.5 D3,
§18.1 item 7, M16-21). A marked plan's `confirm` carries `plan_lines`, the
text plan line by line (the report's own, or for `sv merge` what it printed
before it asked), and `label`, Confirm's text and accessible name, which
names the action. Every run's response carries `outcome`: one sentence and
whether it is an alert. Only a plan run that ended with its marker is called
a plan; a run the server stopped is named by that stop; every other run is
named by its exit code in words. The plan lines count against the output
cap with the rest of the body, and are left out when they would pass it.

At most `MAX_CONCURRENT_RUNS` run at once (503
`busy` past that), and at most one `art fill` (with or without `--choices`;
503 `art_fill_running` for a second while one runs, M24-04): each fill may
ask SteamGridDB, so the server bounds them itself, not only the page. A run
whose process the system will not start is refused and nothing ran
(M25-52): 413 `command_too_long` for a command line over the system's limit
(E2BIG; on Windows 32,767 characters, which a long `--proposal` can reach),
500 `not_started` for any other `OSError` from starting it. Each run has a timeout and an output cap, read as a stream
and counted on the encoded response. The run's whole process tree,
grandchildren included, is killed at exactly three points: when the run
passes its timeout, when its output reaches the cap, and when the server
closes while the run is in progress. The kill uses the OS and lists no
processes: the run's process group on POSIX, its Job Object on Windows
(`_Tree`). No process other than a run is ever opened or signalled. A run
that exits on its own is not killed. On POSIX, anything it started and left
running outlives it. On Windows, its job is closed after every run, which
kills whatever is left. None of the commands the server offers starts a
process.

The run is `[sys.executable, "-P", "-m", "wowlab_core", ...]`: the running
interpreter by absolute path, never a PATH lookup, with the working
directory kept off its import path.
"""

from __future__ import annotations

import base64
import codecs
import collections
import contextlib
import dataclasses
import errno
import functools
import hashlib
import http.server
import importlib.resources
import json
import math
import os
import re
import secrets
import signal
import socket
import socketserver
import stat
import subprocess
import sys
import threading
import time
import urllib.parse
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Any, get_args, override

from wowlab_core.ui import _winjob

__all__ = [
    "DEFAULT_OUTPUT_CAP_BYTES",
    "DEFAULT_TIMEOUT_S",
    "MAX_ART_ADD_BYTES",
    "MAX_BODY_BYTES",
    "MAX_CHAR_MODEL_BYTES",
    "MAX_CONCURRENT_RUNS",
    "MAX_PENDING_CONFIRMS",
    "UiServer",
    "make_server",
    "static_files",
]

DEFAULT_TIMEOUT_S: float = 120.0
"""How long one run may take before its process tree is killed."""

DEFAULT_OUTPUT_CAP_BYTES: int = 16 * 1024 * 1024
"""How many bytes one run may print, stdout and stderr together."""

MAX_BODY_BYTES: int = 64 * 1024
"""The largest POST body the server reads."""

MAX_ART_ADD_BYTES: int = 6 * 1024 * 1024
"""The largest picture `POST /api/art/add` reads (ADR-0046 (2): 6 MiB)."""

MAX_CHAR_MODEL_BYTES: int = 256 * 1024 * 1024
"""The largest `.glb` `GET /api/char-model` serves (M25-43); a larger file
reads as no model."""

MAX_CONCURRENT_RUNS: int = 4
"""Runs in progress at once; one more is refused with 503 `busy`."""

# The leaf the server runs one at a time (M24-04): a fill may ask SteamGridDB.
_ART_FILL: tuple[str, ...] = ("art", "fill")
# The leaf `POST /api/art/add` runs, with the body as its standard input
# (M25-04), and the query fields it takes: the slot, and who the picture is
# for, as the art picker's `art pin` names them. The picture is always `-`.
_ART_ADD_LEAF: tuple[str, ...] = ("art", "add")
_ART_ADD_FIELDS = frozenset({"slot", "character", "account", "flavor"})
_ART_ADD_TEXT_MAX = 200

_LOOPBACK = "127.0.0.1"
_READ_CHUNK = 64 * 1024
# How long a request may sit on a socket operation; an idle connection
# (a browser's speculative one) is dropped after this.
_SOCKET_TIMEOUT_S = 30.0
# How long the readers get to reach end of file once the run has ended.
_DRAIN_GRACE_S = 2.0
# The lingering close after a reply: how long, and how many request bytes
# at most, the server keeps reading and discarding until the client closes,
# so that request bytes still arriving (a body behind a refusal) do not make
# the close an abort that destroys the reply (Windows: WSAECONNABORTED).
_LINGER_S = 2.0
_LINGER_BYTES = MAX_BODY_BYTES + _READ_CHUNK
# How long server_close() waits for runs in progress to be killed.
_CLOSE_WAIT_S = 10.0
_POLL_S = 0.05

# A `--yes` leaf whose plan run has none of §16.1's three shapes is refused
# until it declares what a plan of it is (none does on 2026-10-19).
_EXCLUDED_YES = "--yes with no plan run the UI can confirm"
_EXCLUDED_UI = "the UI itself"
# Leaves refused whole for a reason of their own, by leaf path. `snap export`
# (M16-04) always writes the file it is named, so the reason of the owner's
# 2026-10-15 ruling on `looks page --out` refuses all of it: its FILE is
# required, so refusing only that parameter would leave a leaf no run reaches.
_EXCLUDED_LEAVES: dict[tuple[str, ...], str] = {
    ("ui",): _EXCLUDED_UI,
    ("snap", "export"): "it creates a file anywhere outside an install",
    # M19-09: the owner's ruling of 2026-11-19 (§20.8 decision 9) offers
    # `snap rm` on the command line only. It declares `--yes`, so this entry
    # takes it out of the confirm step too.
    ("snap", "rm"): "removing a snapshot is offered on the command line only",
    # M22-11: `blizzard login` asks for the API client's secret, hidden, in
    # a terminal; a run from the page has no terminal, and a form would hand
    # the secret to the page and a child's input.
    ("blizzard", "login"): "the API client's secret is typed in a terminal, not into a page",
    # M22-11 (conductor's decision in review): `blizzard logout` removes the
    # kept API client at once, with no plan and no confirm step.
    ("blizzard", "logout"): "removing the API client is offered on the command line only",
    # M23-06: `art key set` asks for the SteamGridDB key, hidden, in a
    # terminal, as `blizzard login` asks for the secret; `art key remove`
    # forgets it at once, as `blizzard logout` does.
    ("art", "key", "set"): "the SteamGridDB key is typed in a terminal, not into a page",
    ("art", "key", "remove"): "removing the SteamGridDB key is offered on the command line only",
    # M25-24 (ADR-0043 (1)): an addon site's key is typed in a terminal, as
    # the SteamGridDB key is; removing it is the command line's too.
    ("addons", "key", "set"): "an addon site's key is typed in a terminal, not into a page",
    ("addons", "key", "remove"): "removing an addon site's key is offered on the command line only",
    # M25-04 (ADR-0046 (2)): the page sends a picture's bytes to its own
    # route, `POST /api/art/add`, which runs `art add -`; a form never names
    # a file on this machine for the server to read.
    (
        "art",
        "add",
    ): "the page sends the picture itself, from Choose art: Use my image, never a file's path",
    # M25-40 (ADR-0049): what `wowlab mcp` may hand the player's Claude Code
    # is set only in a terminal, never from a page. `wowlab mcp` itself is
    # the group's callback, not a leaf, so no run reaches it.
    ("mcp", "allow"): "what wowlab mcp may hand your Claude Code is set in a terminal only",
    ("mcp", "deny"): "what wowlab mcp may hand your Claude Code is set in a terminal only",
}

_JSON = "--json"
_YES = "--yes"
_DRY_RUN = "--dry-run"
_EXPECT = "--expect"
_DOCTOR = ("doctor",)
# The plan-run shapes (§16.1), as `/api/commands` names them. Which one a
# `--yes` leaf has is read from what it declares (`_confirm_shape`); the set
# of leaves is the tree's, never listed here.
_SHAPE_DRY_RUN = "dry_run"
_SHAPE_DOCTOR = "doctor"
_SHAPE_DECLINED = "declined"
# What one part of a pin (the `--expect` value read from a declined plan's
# report, one part per pin field, joined by `:`) may be: a journal record id
# or a SHA-256 fit it, and it never starts with `-`.
_PIN = re.compile(r"\A[0-9A-Za-z][0-9A-Za-z._-]{0,127}\Z")
_PIN_JOIN = ":"


def _pin_ok(pin: str | None) -> bool:
    """Whether `pin` is one or more well-formed parts joined by `:`."""
    return pin is not None and all(_PIN.fullmatch(p) for p in pin.split(_PIN_JOIN))


# Refusal code for an unknown, spent or mismatched confirm token.
_CONFIRM_REFUSED = "confirm"
# The longest confirm token read; `secrets.token_urlsafe(32)` is 43 characters.
_MAX_CONFIRM_TOKEN = 128

MAX_PENDING_CONFIRMS: int = 32
"""Confirm tokens kept at once; minting one more forgets the oldest."""
# Parameters refused on a leaf that otherwise runs, by leaf path: whether
# only a true value is refused (else any value is), and why. Owner rulings
# of 2026-10-15.
_REFUSED_PARAMS: Mapping[tuple[str, ...], Mapping[str, tuple[bool, str]]] = {
    ("log", "tail"): {"follow": (True, "a run must end")},
    ("looks", "page"): {"out": (False, "it can create a file anywhere outside an install")},
    # M20-18: `crew scan-log PATH` reads any file it is named; from the UI it
    # reads only the flavor's Logs folder (M20-19: every log there not read
    # before).
    ("crew", "scan-log"): {
        "path": (
            False,
            "from the UI only the game's Logs folder is read: every combat log there not read before",
        )
    },
    # M15-06 (§17.1 "In the UI"): from the UI an extracted file goes only to
    # its default place under the user data directory; `--out` names another
    # file there or, as `-`, sends the file's bytes to the output.
    ("casc", "cat"): {
        "out": (False, "from the UI a file goes only to its default place in wowlab's data folder")
    },
    # M15-11 (§17.1 "In the UI", §17.6): from the UI a character's model goes
    # only to its default place, characters/ in the build's folder.
    ("char", "model"): {
        "out": (
            False,
            "from the UI the model goes only to its default place in wowlab's data folder",
        )
    },
    # M21-08: from the UI the export is shown to copy; no file is written.
    ("char", "sim-export"): {
        "out": (False, "from the UI the export is shown to copy, not written")
    },
    # M25-36: the same for the SimulationCraft profile.
    ("char", "simc"): {"out": (False, "from the UI the profile is shown to copy, not written")},
    # M22-19: `share show|diff|save --file PATH` reads any text file it is
    # named; from the UI a share string is only pasted into the page.
    ("share", "show"): {
        "file": (False, "from the UI a share string is pasted, not read from a file")
    },
    ("share", "diff"): {
        "file": (False, "from the UI a share string is pasted, not read from a file")
    },
    ("share", "save"): {
        "file": (False, "from the UI a share string is pasted, not read from a file")
    },
    # M25-20: `char proposal --file PATH` reads any file it is named;
    # from the UI the page reads the dropped file itself and passes its text.
    ("char", "proposal"): {
        "file": (False, "from the UI a proposal is dropped into the page, not read from a file")
    },
    # M25-18 (security review): `--apply PROPOSAL` reads any file it is
    # named; from the UI no proposal file is read. M25-19: the Keybinds tab
    # sends the proposal it built as `--proposal` text instead, through the
    # confirm step; the plan's pin (`target_sha256`) covers that text.
    ("binds", "coach"): {"apply": (False, "from the UI a proposal file is not read")},
    ("macros", "fix"): {"apply": (False, "from the UI a proposal file is not read")},
    # M25-25: `addons install --file PATH` reads any file it is named; from
    # the UI an addon's archive comes from GitHub, kept by its hash in
    # wowlab's data folder.
    ("addons", "install"): {
        "file": (False, "from the UI an addon's archive comes from GitHub, never a file's path")
    },
    # M25-37: from the UI a desired-state file is written only to its
    # default place in wowlab's data folder, and only the files there are
    # planned; the page never names a path for either.
    ("state", "import"): {
        "out": (
            False,
            "from the UI the file goes only to its default place in wowlab's data folder",
        ),
        # Security review: the page never writes over a file the player edited.
        "replace": (True, "from the UI a desired-state file already there is never written over"),
    },
    ("state", "plan"): {
        "file": (False, "from the UI only the files in wowlab's data folder are planned")
    },
    # M23-08 (security review): `art clear --pins` drops every pin at once,
    # with no plan and no confirm step.
    ("art", "clear"): {"pins": (True, "dropping every pin is offered on the command line only")},
}
# Flags the server gives a leaf on every run, as it gives `--json`, and never
# the page, by leaf path (M16-42). `sv dump` reads any file it is named, so
# from the UI it reads only one in the install: `--install-only` refuses any
# other before reading a byte of it. A leaf here that does not declare its
# flag as a plain flag is excluded (`_EXCLUDED_FORCED`), never run without it.
_FORCED_FLAGS: Mapping[tuple[str, ...], tuple[str, ...]] = {
    ("sv", "dump"): ("--install-only",),
}
_EXCLUDED_FORCED = "a flag the UI always passes is missing"


# ─── the page shell ──────────────────────────────────────────────────────────


def _template(name: str) -> str:
    return (importlib.resources.files(__name__) / "templates" / name).read_text(encoding="utf-8")


def _hash_source(text: str) -> str:
    digest = hashlib.sha256(text.encode("utf-8")).digest()
    return "'sha256-" + base64.b64encode(digest).decode("ascii") + "'"


# The companion's quality colours (docs/design/COMPANION.md, M18-05), by the
# shipped slot table's quality word: the game's own blues and purples are
# too dark to read on the page's dark cards. A word not here keeps the
# table's colour (`gear.colour_rgb`).
_QUALITY_COLOURS = {
    "Poor": "9d9d9d",
    "Common": "e7eaee",
    "Uncommon": "3ddc68",
    "Rare": "4da3ff",
    "Epic": "b970f7",
    "Legendary": "ff9a2e",
}


def _colour_rules() -> str:
    """Two rules per colour code of the shipped slot table that has a
    colour: an item name of that code (class `gear.colour_class`), in the
    gear (`.gear-name`) and in a sentence (`.item-name`), is drawn in the
    companion's colour for the code's quality word, else in
    `gear.colour_rgb`'s. Only the shipped table is read, never the player's
    (the page reads nothing from the home folder): a code only the player's
    table names is drawn in the text colour. Both helpers return only
    `[0-9a-z_-]` and hex digits, so a rule cannot carry anything else."""
    from wowlab_core import gear

    table = gear.shipped_slot_table()
    rules = ["/* item names in their quality colour, from the shipped gear_slots.toml */"]
    for code in table.quality:
        name, rgb = gear.colour_class(code), gear.colour_rgb(code, table)
        if name is None or rgb is None:
            continue
        rgb = _QUALITY_COLOURS.get(table.quality[code], rgb)
        rules.append(f".gear-name.{name} {{ color: #{rgb}; }}")
        rules.append(f".item-name.{name} {{ color: #{rgb}; }}")
    return "\n".join(rules) + "\n"


# The companion's fonts (ADR-0035 and its amendments of 2026-10-26 and
# 2026-11-14): eight WOFF2 files in `templates/fonts/`, copied unchanged from
# Google Fonts, each written into the page's own style as one `@font-face`
# with a `data:` URL. Inter and Sora are variable files: Google serves one
# file per subset for the weight range, so the rule names the range.
# The two `unicode-range` values are those of Google's stylesheet for the
# `latin` and `latin-ext` subsets; a glyph outside both falls back, per
# character, to the next face in the page's font stack.
_LATIN_RANGE = (
    "U+0000-00FF, U+0131, U+0152-0153, U+02BB-02BC, U+02C6, U+02DA, U+02DC, U+0304, U+0308, "
    "U+0329, U+2000-206F, U+20AC, U+2122, U+2191, U+2193, U+2212, U+2215, U+FEFF, U+FFFD"
)
_LATIN_EXT_RANGE = (
    "U+0100-02BA, U+02BD-02C5, U+02C7-02CC, U+02CE-02D7, U+02DD-02FF, U+0304, U+0308, U+0329, "
    "U+1D00-1DBF, U+1E00-1E9F, U+1EF2-1EFF, U+2020, U+20A0-20AB, U+20AD-20C4, U+2113, "
    "U+2C60-2C7F, U+A720-A7FF"
)
# File name, family, style, weight, unicode-range: ADR-0035's table, in its order.
_FONTS: tuple[tuple[str, str, str, str, str], ...] = (
    ("ibm-plex-mono-400-latin.woff2", "IBM Plex Mono", "normal", "400", _LATIN_RANGE),
    ("ibm-plex-mono-400-latin-ext.woff2", "IBM Plex Mono", "normal", "400", _LATIN_EXT_RANGE),
    ("ibm-plex-mono-500-latin.woff2", "IBM Plex Mono", "normal", "500", _LATIN_RANGE),
    ("ibm-plex-mono-500-latin-ext.woff2", "IBM Plex Mono", "normal", "500", _LATIN_EXT_RANGE),
    ("inter-latin.woff2", "Inter", "normal", "400 600", _LATIN_RANGE),
    ("inter-latin-ext.woff2", "Inter", "normal", "400 600", _LATIN_EXT_RANGE),
    ("sora-latin.woff2", "Sora", "normal", "600 700", _LATIN_RANGE),
    ("sora-latin-ext.woff2", "Sora", "normal", "600 700", _LATIN_EXT_RANGE),
)


def _font_rules() -> str:
    """One `@font-face` per file of `_FONTS`, its bytes as a base64 `data:`
    URL (ADR-0035). Only the package's own files are read; the family, style,
    weight and range are the constants above, so a rule holds nothing else."""
    folder = importlib.resources.files(__name__) / "templates" / "fonts"
    rules = ["/* the companion's fonts, from this package's fonts/ folder (SIL OFL 1.1) */"]
    for name, family, style, weight, ranges in _FONTS:
        data = base64.b64encode((folder / name).read_bytes()).decode("ascii")
        rules.append(
            "@font-face {"
            f' font-family: "{family}"; font-style: {style}; font-weight: {weight};'
            f' src: url(data:font/woff2;base64,{data}) format("woff2");'
            f" unicode-range: {ranges}; }}"
        )
    return "\n".join(rules) + "\n"


def _looks_sources() -> tuple[str, str]:
    """The hash sources of the looks page's own script and style
    (`lookspage._SCRIPT`, `lookspage._STYLE`), hashed as `lookspage` hashes
    them for its own CSP (SHA-256 of the UTF-8 text). The Looks view shows
    that page in a `srcdoc` frame (M14-04, §16.3), and a `srcdoc` document
    runs under the CSP of the page that holds it, so the shell's CSP names
    these two and nothing else of it. Its JSON block is
    `type="application/json"` and runs nothing."""
    from wowlab_core import lookspage

    return _hash_source(lookspage._SCRIPT), _hash_source(lookspage._STYLE)


# three.js (ADR-0034, M25-16): release r185, copied unchanged from its npm
# tarball into `templates/vendor/three/` (provenance and pins in its
# `PROVENANCE.toml`, held by `test_ui_viewer.py`): the release's `build/`
# files at the top, its `examples/jsm/` files under `addons/` (the repository
# ignores every `build/` folder), so their relative imports still resolve.
# The server serves these six files, and nothing else of that folder, each at
# `/vendor/three/` plus its path there, with no session key: a module import
# cannot send `X-Wowlab-Session`, and they hold nothing of the player's. The page's
# import map maps the bare `three` to the module build and `three/addons/`
# to the add-ons, which import `three` by that name and each other by
# relative path, and gives each file's SHA-256 as its integrity; the CSP's
# `script-src` names the same hashes, so the policy stays hash-only (checked
# in Chromium, M25-16). The page loads them only when a model is shown.
_VENDOR_PREFIX = "/vendor/three/"
_VENDOR_FILES: tuple[str, ...] = (
    "three.module.min.js",
    "three.core.min.js",
    "addons/loaders/GLTFLoader.js",
    "addons/controls/OrbitControls.js",
    "addons/utils/BufferGeometryUtils.js",
    "addons/utils/SkeletonUtils.js",
)
_VENDOR_IMPORTS: dict[str, str] = {
    "three/core": _VENDOR_PREFIX + "three.core.min.js",
    "three": _VENDOR_PREFIX + "three.module.min.js",
    "three/addons/": _VENDOR_PREFIX + "addons/",
}


@functools.cache
def _vendor() -> dict[str, bytes]:
    """Each served three.js file's route path -> its bytes, read once from
    the package."""
    folder = importlib.resources.files(__name__) / "templates" / "vendor" / "three"
    found: dict[str, bytes] = {}
    for name in _VENDOR_FILES:
        node = folder
        for part in name.split("/"):
            node = node / part
        found[_VENDOR_PREFIX + name] = node.read_bytes()
    return found


def _integrity(data: bytes) -> str:
    """Subresource-integrity metadata for `data`: `sha256-` and the base64
    digest, the same digest a CSP hash source names."""
    return "sha256-" + base64.b64encode(hashlib.sha256(data).digest()).decode("ascii")


def _import_map() -> str:
    """The page's import map (ADR-0034): the two names three.js is imported
    by, and every served file's integrity. Only constants and hashes of the
    package's own files, so it holds nothing else."""
    integrity = {path: _integrity(data) for path, data in _vendor().items()}
    return json.dumps({"imports": _VENDOR_IMPORTS, "integrity": integrity}, ensure_ascii=True)


@functools.cache
def _shell() -> tuple[bytes, str]:
    """The page (its script and style inline) and the CSP that allows them,
    and the looks page's script and style for the Looks view's frame. The
    style is `page.css`, then the colour rules, then the font rules. The
    `script-src` names, after the page's script and the looks page's, the
    import map and each served three.js file (ADR-0034)."""
    style = _template("page.css") + _colour_rules() + _font_rules()
    script = _template("page.js")
    import_map = _import_map()
    page = (
        _template("page.html")
        .replace("<!--wowlab:style-->", style)
        .replace("<!--wowlab:importmap-->", import_map)
        .replace("<!--wowlab:script-->", script)
    )
    looks_script, looks_style = _looks_sources()
    vendor = " ".join(f"'{_integrity(data)}'" for data in _vendor().values())
    csp = "; ".join(
        [
            "default-src 'none'",
            f"script-src {_hash_source(script)} {looks_script} {_hash_source(import_map)} {vendor}",
            f"style-src {_hash_source(style)} {looks_style}",
            "font-src data:",
            # ADR-0034's amendment of 2026-12-07 (M25-43): `blob:`, the
            # addresses the browser makes for the textures inside a `.glb`
            # it already holds, in connect-src and img-src and nowhere else.
            "connect-src 'self' blob:",
            # ADR-0040 (1), M22-10: the two picture hosts, and img-src only.
            "img-src 'self' " + " ".join(_image_origins().values()) + " blob:",
            "frame-ancestors 'none'",
            "base-uri 'none'",
            "form-action 'none'",
        ]
    )
    return page.encode("utf-8"), csp


def static_files() -> Mapping[str, bytes]:
    """Every URL path served as a static file, with its exact bytes. All of
    it is template text from this package's `templates/` folder, but for the
    colour rules made from the shipped slot table (`_colour_rules`) and the
    font rules made from the pinned files in `templates/fonts/`
    (`_font_rules`)."""
    return {"/": _shell()[0]}


# ─── the looks page (M14-04, §16.3) ──────────────────────────────────────────


def _is_link(path: Path) -> bool:
    """`path` itself is a symlink, or on Windows a junction (not followed)."""
    try:
        st = path.lstat()
    except (OSError, ValueError):
        return False
    if stat.S_ISLNK(st.st_mode):
        return True
    try:
        return path.is_junction()
    except OSError:
        return True


def _looks_page_body(cap: int) -> bytes:
    """The `/api/looks-page` body: `{"page": <text>}`, the page `wowlab looks
    page` last wrote to its default place. The path is
    `lookspage.default_page_path()`, built here; nothing in a request names
    it. Read only, without blocking, and never through a link: refused
    (`_RefusedError`) when `pages/` or the file is a link, when the file is
    not a regular file, does not begin with `lookspage.PAGE_HEADER`, is not
    UTF-8, or its body would pass `cap` bytes; 404 `no_page` when there is
    none. The text is escaped as a run's output is (`_json_text`)."""
    from wowlab_core import lookspage

    path = lookspage.default_page_path()
    if _is_link(path.parent) or _is_link(path):
        raise _RefusedError(403, "not_a_page")
    try:
        fd = os.open(
            path,
            os.O_RDONLY
            | getattr(os, "O_NONBLOCK", 0)
            | getattr(os, "O_NOCTTY", 0)
            | getattr(os, "O_NOFOLLOW", 0)
            | getattr(os, "O_BINARY", 0),
        )
    except FileNotFoundError:
        raise _RefusedError(404, "no_page") from None
    except (OSError, ValueError):
        raise _RefusedError(403, "not_a_page") from None
    chunks: list[bytes] = []
    size = 0
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise _RefusedError(403, "not_a_page")
        while size <= cap:
            chunk = os.read(fd, _READ_CHUNK)
            if not chunk:
                break
            chunks.append(chunk)
            size += len(chunk)
    except OSError:
        raise _RefusedError(403, "not_a_page") from None
    finally:
        os.close(fd)
    if size > cap:
        raise _RefusedError(403, "too_large")
    data = b"".join(chunks)
    del chunks
    if not data.startswith(lookspage.PAGE_HEADER):
        raise _RefusedError(403, "not_a_page")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise _RefusedError(403, "not_a_page") from None
    del data
    body = b'{"page": "' + _json_text(text) + b'"}'
    if len(body) > cap:
        raise _RefusedError(403, "too_large")
    return body


# ─── the Click tree ──────────────────────────────────────────────────────────


@dataclass(frozen=True)
class _Param:
    """One declared parameter of a leaf, as the argv builder reads it."""

    name: str
    kind: str  # "argument", "option" or "flag"
    multiple: bool
    opt: str  # the option text a value is attached to, or the flag's; "" for an argument
    required: bool
    help: str
    supported: bool  # False: a shape this builder does not pass (any value is refused)


@dataclass(frozen=True)
class _Leaf:
    path: tuple[str, ...]
    help: str
    params: Mapping[str, _Param]
    json_opt: str | None
    excluded: str | None
    # The plan-run shape of a `--yes` leaf that goes through the confirm step
    # (`_SHAPE_DRY_RUN`, `_SHAPE_DOCTOR` or `_SHAPE_DECLINED`); None for
    # every other leaf.
    confirm: str | None = None
    # For `_SHAPE_DECLINED`: the fields of the plan's report whose values,
    # joined by `:`, the confirmed run passes back as `--expect`
    # (`cli.EXPECT_FIELDS`).
    pin: tuple[str, ...] | None = None
    # The flags the server adds to every run of this leaf (`_FORCED_FLAGS`).
    forced: tuple[str, ...] = ()


def _opts(param: Any) -> list[str]:
    return [*getattr(param, "opts", ()), *getattr(param, "secondary_opts", ())]


@functools.cache
def _cli_contract() -> tuple[str, Mapping[tuple[str, ...], tuple[str, ...]]]:
    """What the CLI exports for the declined shape (§16.1): the line
    `_confirm` ends a declined run with, and the report fields each command
    that declares `--expect` names its pin in."""
    from wowlab_core import cli

    return cli.CONFIRM_DECLINED, dict(cli.EXPECT_FIELDS)


def _value_option(param: Any, opt: str) -> bool:
    """Whether `param` is an option that takes exactly one value at `opt`."""
    return (
        not getattr(param, "is_flag", False)
        and getattr(param, "param_type_name", "") == "option"
        and opt in getattr(param, "opts", ())
        and getattr(param, "nargs", 1) == 1
        and not getattr(param, "multiple", False)
        and not getattr(param, "count", False)
    )


def _plain_flag(param: Any, opt: str) -> bool:
    """Whether `param` is a flag that giving `opt` alone turns on: no
    `--no-…` twin, no count, no other flag value."""
    return (
        bool(getattr(param, "is_flag", False))
        and opt in getattr(param, "opts", ())
        and not getattr(param, "secondary_opts", ())
        and getattr(param, "flag_value", True) is True
        and not getattr(param, "count", False)
    )


def _confirm_shape(
    path: tuple[str, ...],
    json_opt: str | None,
    yes: Any,
    dry_run: Any | None,
    expect: Any | None,
) -> str | None:
    """The plan-run shape of a `--yes` leaf, read from what it declares
    (§16.1), or None when it has none (it is then excluded): a leaf with no
    `--json` to read a marker from, or whose `--yes` is not a plain flag,
    has none. Else: a plain `--dry-run` flag is the dry-run shape (`--dry-run
    --json`); `doctor` is its own; a leaf with no `--dry-run` that declares
    a one-value `--expect` and whose report field for it the CLI exports
    (`cli.EXPECT_FIELDS`) is the declined shape (`--json` alone, ended by
    `_confirm`'s `cli.CONFIRM_DECLINED`). Nothing else."""
    if json_opt is None or not _plain_flag(yes, _YES):
        return None
    if dry_run is not None:
        return _SHAPE_DRY_RUN if _plain_flag(dry_run, _DRY_RUN) else None
    if path == _DOCTOR:
        return _SHAPE_DOCTOR
    if expect is not None and _value_option(expect, _EXPECT) and path in _cli_contract()[1]:
        return _SHAPE_DECLINED
    return None


def _read_param(param: Any) -> _Param:
    name = str(param.name)
    help_text = str(getattr(param, "help", None) or "")
    required = bool(getattr(param, "required", False))
    nargs = getattr(param, "nargs", 1)
    if getattr(param, "param_type_name", "") == "argument":
        return _Param(name, "argument", nargs == -1, "", required, help_text, nargs in (1, -1))
    opts = [str(o) for o in getattr(param, "opts", ())]
    long = [o for o in opts if o.startswith("--")]
    opt = long[0] if long else (opts[0] if opts else "")
    if getattr(param, "is_flag", False):
        supported = (
            not getattr(param, "secondary_opts", ())
            and getattr(param, "flag_value", True) is True
            and not getattr(param, "count", False)
            and bool(opt)
        )
        return _Param(name, "flag", False, opt, required, help_text, supported)
    supported = nargs == 1 and not getattr(param, "count", False) and bool(long)
    multiple = bool(getattr(param, "multiple", False))
    return _Param(name, "option", multiple, opt, required, help_text, supported)


def _leaves(command: Any, path: tuple[str, ...] = ()) -> Iterable[tuple[tuple[str, ...], Any]]:
    if hasattr(command, "list_commands"):
        from typer._click import Context

        ctx = Context(command)
        for name in command.list_commands(ctx):
            sub = command.get_command(ctx, name)
            if sub is not None:
                yield from _leaves(sub, (*path, str(name)))
    else:
        yield path, command


def _read_tree(root: Any) -> dict[tuple[str, ...], _Leaf]:
    leaves: dict[tuple[str, ...], _Leaf] = {}
    for path, command in _leaves(root):
        params: dict[str, _Param] = {}
        json_opt: str | None = None
        yes: list[Any] = []
        dry_run: list[Any] = []
        expect: list[Any] = []
        for param in getattr(command, "params", ()):
            opts = _opts(param)
            if _YES in opts:
                yes.append(param)
            if _DRY_RUN in opts:
                dry_run.append(param)
            if _EXPECT in opts:
                expect.append(param)
            if _JSON in opts:
                json_opt = _JSON
                continue  # the server adds it itself; it is not a parameter here
            if getattr(param, "hidden", False):
                # An option `--help` does not show (`doctor --offline`, a
                # no-op kept for old scripts, M16-07) is not offered here,
                # and a request that names it is an unknown parameter.
                continue
            params[str(param.name)] = _read_param(param)
        excluded = None
        confirm = None
        pin = None
        forced = _FORCED_FLAGS.get(path, ())
        for flag in forced:
            owners = [p for p in getattr(command, "params", ()) if flag in _opts(p)]
            if len(owners) == 1 and _plain_flag(owners[0], flag):
                params.pop(str(owners[0].name), None)
            else:
                excluded = _EXCLUDED_FORCED
        if yes:
            if len(yes) == 1 and len(dry_run) <= 1 and len(expect) <= 1:
                confirm = _confirm_shape(
                    path,
                    json_opt,
                    yes[0],
                    dry_run[0] if dry_run else None,
                    expect[0] if expect else None,
                )
            if confirm is None:
                excluded = excluded or _EXCLUDED_YES
            else:
                # The server adds these itself, as it adds `--json`: the
                # plan run never carries `--yes`, and only a token adds it,
                # with the `--expect` value read from the plan's own report.
                own = [*yes, *(dry_run if confirm == _SHAPE_DRY_RUN else ())]
                if confirm == _SHAPE_DECLINED:
                    own += expect
                    pin = _cli_contract()[1][path]
                for param in own:
                    params.pop(str(param.name), None)
        if path in _EXCLUDED_LEAVES:
            excluded = _EXCLUDED_LEAVES[path]
        if excluded is not None:
            confirm = None
            pin = None
        # What `--help` prints: Click cuts the help at a form feed, after
        # which the command names its --json model for the command reference.
        help_text = str(getattr(command, "help", None) or "").split("\f", 1)[0].strip()
        leaves[path] = _Leaf(path, help_text, params, json_opt, excluded, confirm, pin, forced)
    return leaves


def _home() -> str:
    """The home folder, so the page can show it as `~` (§15.6); "" when it
    cannot be read or is the file system root."""
    try:
        home = str(Path.home())
    except (RuntimeError, KeyError, OSError):
        return ""
    return "" if home in ("", os.sep) else home


def _describe(leaf: _Leaf) -> dict[str, Any]:
    refused = _REFUSED_PARAMS.get(leaf.path, {})
    return {
        "path": list(leaf.path),
        "help": leaf.help,
        "excluded": leaf.excluded,
        "confirm": leaf.confirm,
        "params": [
            {
                "name": p.name,
                "label": p.opt or p.name,
                "kind": p.kind,
                "multiple": p.multiple,
                "required": p.required,
                "help": p.help,
                "refused": refused[p.name][1] if p.name in refused else None,
            }
            for p in leaf.params.values()
            if p.supported
        ],
    }


# ─── building the argv ───────────────────────────────────────────────────────


class _RefusedError(Exception):
    def __init__(self, status: int, code: str) -> None:
        super().__init__(code)
        self.status = status
        self.code = code


# What `Popen` raises for a command line too long to start (M25-52): E2BIG
# on POSIX, and on Windows `CreateProcess`'s ERROR_FILENAME_EXCED_RANGE
# (206), whose command line holds at most 32,767 characters. A long
# `--proposal` or `char proposal TEXT` can reach it.
_TOO_LONG_WINERROR = 206


def _not_started(exc: OSError) -> tuple[int, str]:
    """The refusal for a run whose process could not start: 413
    `command_too_long` when its command line was too long, else 500
    `not_started`. Either way nothing ran."""
    if exc.errno == errno.E2BIG or getattr(exc, "winerror", None) == _TOO_LONG_WINERROR:
        return 413, "command_too_long"
    return 500, "not_started"


def _text(value: object) -> str:
    """A single value as argv text: a str or an int (never a bool)."""
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        raise _RefusedError(403, "bad_value")
    text = str(value)
    if "\x00" in text:
        raise _RefusedError(403, "bad_value")
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:  # a lone surrogate from JSON
        raise _RefusedError(403, "bad_value") from None
    return text


@dataclass(frozen=True)
class _Argv:
    """One run's argv after the `wowlab` prefix, from declared parameters
    only, in the three places the server puts its own options: `head` (the
    leaf's path and the options given), then the server's options, then
    `tail` (`--` and the arguments, or nothing)."""

    head: tuple[str, ...]
    json_opt: str | None
    tail: tuple[str, ...]
    shape: str | None

    def _json(self) -> list[str]:
        return [self.json_opt] if self.json_opt is not None else []

    def plan(self) -> list[str]:
        """What runs for a request with no token: for a leaf of the dry-run
        shape `--dry-run --json`, else `--json` alone; never `--yes`, never
        `--expect`."""
        dry_run = [_DRY_RUN] if self.shape == _SHAPE_DRY_RUN else []
        return [*self.head, *dry_run, *self._json(), *self.tail]

    def confirmed(self, pin: str | None = None) -> list[str]:
        """The plan with `--dry-run` taken out and `--yes` added as its own
        element after `--json`: the last element when there is no `--`. For
        the declined shape, `--expect=<pin>` follows `--yes`, with the pin
        read from the plan's report; it has no confirmed run without one."""
        if self.shape is None:
            raise ValueError("only a leaf of the confirm step has a confirmed run")
        if self.shape != _SHAPE_DECLINED:
            return [*self.head, *self._json(), _YES, *self.tail]
        if not _pin_ok(pin):
            raise ValueError("a confirmed run of the declined shape needs its plan's pin")
        return [*self.head, *self._json(), _YES, f"{_EXPECT}={pin}", *self.tail]


def _build_argv(leaf: _Leaf, params: Mapping[str, object]) -> list[str]:
    """The argv after the `wowlab` prefix, from declared parameters only (for
    a leaf of the confirm step, its plan run)."""
    return _build(leaf, params).plan()


def _build(leaf: _Leaf, params: Mapping[str, object]) -> _Argv:
    """`_build_argv` in its parts, so the plan and its confirmed run are the
    same request's."""
    if leaf.excluded is not None:
        raise _RefusedError(403, "excluded")
    for key in params:
        if key not in leaf.params:
            raise _RefusedError(403, "unknown_parameter")
    refused = _REFUSED_PARAMS.get(leaf.path, {})
    for key, (only_true, _) in refused.items():
        if key in params and (not only_true or params[key] is True):
            raise _RefusedError(403, "excluded")
    options: list[str] = []
    arguments: list[str] = []
    skipped_argument = False
    for name, param in leaf.params.items():
        if name not in params:
            if param.kind == "argument":
                skipped_argument = True
            continue
        value = params[name]
        if not param.supported:
            raise _RefusedError(403, "bad_value")
        if param.kind == "flag":
            if not isinstance(value, bool):
                raise _RefusedError(403, "bad_value")
            if value:
                options.append(param.opt)
            continue
        if param.multiple:
            if not isinstance(value, list):
                raise _RefusedError(403, "bad_value")
            values = [_text(v) for v in value]
        else:
            values = [_text(value)]
        if param.kind == "argument":
            if skipped_argument:
                # An earlier argument left out would shift this one into its place.
                raise _RefusedError(403, "bad_value")
            arguments.extend(values)
        else:
            options.extend(f"{param.opt}={v}" for v in values)
    tail = ("--", *arguments) if arguments else ()
    return _Argv((*leaf.path, *leaf.forced, *options), leaf.json_opt, tail, leaf.confirm)


# ─── running one command ─────────────────────────────────────────────────────


# Characters escaped in a run's output even though JSON allows them raw: the
# HTML-significant ones and the two line separators that end a JavaScript
# line (M13-25), so the body never holds `</script>` or a raw U+2028.
_JSON_EXTRA_ESCAPES = str.maketrans(
    {
        "<": "\\u003c",
        ">": "\\u003e",
        "&": "\\u0026",
        chr(0x2028): "\\u2028",
        chr(0x2029): "\\u2029",
    }
)


def _json_text(text: str) -> bytes:
    """`text` as the inside of a JSON string, UTF-8 (`ensure_ascii=False`,
    plus `_JSON_EXTRA_ESCAPES`): what it costs in the response body."""
    inside = json.dumps(text, ensure_ascii=False)[1:-1]
    return inside.translate(_JSON_EXTRA_ESCAPES).encode("utf-8")


class _Capture:
    """stdout and stderr of one run, read as streams and kept already encoded
    as the inside of JSON strings: at most `cap` bytes of response body,
    both together. A byte that is not UTF-8 becomes U+FFFD (3 bytes), and an
    escaped character costs its escape. Past the cap, reading stops and
    `full` is set; memory stays near the cap."""

    def __init__(self, cap: int) -> None:
        self.cap = cap
        self.lock = threading.Lock()
        self.pieces: dict[str, list[bytes]] = {"stdout": [], "stderr": []}
        self.used = 0
        self.truncated = False
        self.full = threading.Event()

    def _keep(self, name: str, text: str) -> bool:
        """Keep what fits of `text`; False once the cap is reached."""
        if not text:
            return True
        encoded = _json_text(text)
        with self.lock:
            room = self.cap - self.used
            if len(encoded) <= room:
                self.pieces[name].append(encoded)
                self.used += len(encoded)
                return True
            # The longest prefix that fits, cut between characters.
            low, high = 0, len(text)
            while low < high:
                mid = (low + high + 1) // 2
                if len(_json_text(text[:mid])) <= room:
                    low = mid
                else:
                    high = mid - 1
            fitted = _json_text(text[:low])
            self.pieces[name].append(fitted)
            self.used += len(fitted)
            self.truncated = True
            self.full.set()
            return False

    def pump(self, stream: IO[bytes], name: str) -> None:
        read = getattr(stream, "read1", stream.read)
        decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        try:
            while True:
                chunk = read(_READ_CHUNK)
                if not self._keep(name, decoder.decode(chunk, final=not chunk)):
                    return
                if not chunk:
                    return
        except (OSError, ValueError):
            return

    def body(self, name: str) -> list[bytes]:
        with self.lock:
            return list(self.pieces[name])


@dataclass
class _Run:
    exit_code: int
    stdout: list[bytes]  # the inside of a JSON string, UTF-8
    stderr: list[bytes]
    timed_out: bool
    truncated: bool
    # For a leaf of the confirm step: what the page is offered (`_Confirm`).
    confirm: Mapping[str, object] | None = None
    # How the run ended, in words, and whether that is an alert (`_outcome`,
    # M16-21): set by `run_leaf` for every request's run.
    outcome: Mapping[str, object] | None = None

    def response(self) -> list[bytes]:
        """The JSON body, in pieces, never joined into one copy."""
        head = (
            f'{{"exit_code": {self.exit_code}, "timed_out": {json.dumps(self.timed_out)}, '
            f'"truncated": {json.dumps(self.truncated)}, '
        )
        if self.outcome is not None:
            said = json.dumps(self.outcome, ensure_ascii=True).translate(_JSON_EXTRA_ESCAPES)
            head += f'"outcome": {said}, '
        head += '"stdout": "'
        end = b'"}'
        if self.confirm is not None:
            offer = json.dumps(self.confirm, ensure_ascii=True).translate(_JSON_EXTRA_ESCAPES)
            end = b'", "confirm": ' + offer.encode("ascii") + b"}"
        return [head.encode("ascii"), *self.stdout, b'", "stderr": "', *self.stderr, end]

    def report(self) -> dict[str, Any] | None:
        """The JSON object the run printed on stdout, when it exited 0, whole
        (no timeout, nothing cut), and stdout is exactly one JSON object;
        else None. A marker of the dry-run or doctor shape is read only from
        this."""
        if self.exit_code != 0:
            return None
        return self._object()

    def declined(self) -> dict[str, Any] | None:
        """The declined shape's marker (§16.1): the run exited 1, whole, its
        stderr's last line is exactly `cli.CONFIRM_DECLINED` (what `_confirm`
        prints when it gets no answer), and stdout is exactly one JSON
        object, the report printed with it; that report, else None. Exit 1
        without that last line (unresolved conflicts, an error), and every
        other exit, are not the marker."""
        if self.exit_code != 1:
            return None
        stderr = self._text(self.stderr)
        if stderr is None:
            return None
        lines = stderr.replace("\r\n", "\n").split("\n")
        if len(lines) < 2 or lines[-1] != "" or lines[-2] != _cli_contract()[0]:
            return None
        return self._object()

    def _object(self) -> dict[str, Any] | None:
        if self.timed_out or self.truncated:
            return None
        text = self._text(self.stdout)
        if text is None:
            return None
        try:
            value = json.loads(text)
        except (ValueError, RecursionError):
            return None
        return value if isinstance(value, dict) else None

    @staticmethod
    def _text(pieces: list[bytes]) -> str | None:
        """What one stream printed: the pieces are the inside of a JSON
        string (`_json_text`)."""
        try:
            text = json.loads(b'"' + b"".join(pieces) + b'"')
        except (ValueError, RecursionError):
            return None
        return text if isinstance(text, str) else None


@dataclass(frozen=True)
class _Offer:
    """What a plan run ended with, read in Python (§14.5 D3): whether it
    ended with its shape's marker, the sentence the page shows beside the
    plan, the parameter the player must fill to be offered Confirm, and for
    the declined shape the pin its confirmed run passes as `--expect`."""

    marked: bool
    note: str | None = None
    needs: str | None = None
    pin: str | None = None
    # The text plan, line by line, shown above Confirm (M16-21): only for a
    # marked plan.
    plan_lines: tuple[str, ...] = ()


def _offer(leaf: _Leaf, run: _Run, cap: int) -> _Offer:
    """The plan run's outcome by its shape's marker (§16.1), with the plan's
    lines when it has them (`_plan_lines`) and they fit: the lines repeat
    text the body already holds, so they count against the same output cap
    (`cap`) as stdout and stderr together, encoded as they are sent, and
    when they would pass it none is sent. Anything that is not the marker
    offers nothing."""
    found = _marked_offer(leaf, run)
    if not found.marked:
        return found
    lines = _plan_lines(leaf, run)
    used = sum(len(piece) for piece in (*run.stdout, *run.stderr))
    if lines and used + len(_encoded(list(lines))) > cap:
        lines = ()
    note = found.note
    if leaf.confirm == _SHAPE_DECLINED and note is not None:
        lead = _DECLINED_LEAD if lines else _DECLINED_LEAD_BELOW
        note = f"{lead} {note}"
    elif not lines and note is None:
        note = _DETAILS_NOTE
    return dataclasses.replace(found, note=note, plan_lines=lines)


def _encoded(value: object) -> bytes:
    """`value` as the response carries it (`_Run.response`)."""
    return json.dumps(value, ensure_ascii=True).translate(_JSON_EXTRA_ESCAPES).encode("ascii")


# The note beside a marked plan that has no lines of its own and no other
# note: what Confirm would change is only in the report (M16-21).
_DETAILS_NOTE = "Open Details, below, to see what Confirm would change."
# The first sentence of a declined plan's note, with its lines above Confirm,
# or, when they did not fit, with the plan only in the command's own text
# below.
_DECLINED_LEAD = "The plan above is what the command shows before it asks you to say yes."
_DECLINED_LEAD_BELOW = (
    "The plan is the text below, which the command shows before it asks you to say yes."
)

# The prompt `_confirm` prints before the declined line, without a line end.
_PROMPT = re.compile(r".*\[y/N\]:\s*")


def _plan_lines(leaf: _Leaf, run: _Run) -> tuple[str, ...]:
    """The plan as the terminal shows it, for the page to put above Confirm
    (§18.1 item 7): the report's own `plan_lines` when it holds a list of
    strings (`snap restore`, `profile apply`, `undo`); for the declined shape
    without one (`sv merge`), what stderr held before `_confirm` asked, its
    prompt and its declined line left out; else none."""
    report = run.declined() if leaf.confirm == _SHAPE_DECLINED else run.report()
    if report is not None:
        given = report.get("plan_lines")
        if isinstance(given, list) and given and all(isinstance(x, str) for x in given):
            return tuple(given)
    if leaf.confirm != _SHAPE_DECLINED:
        return ()
    stderr = _Run._text(run.stderr)
    if stderr is None:
        return ()
    lines = stderr.replace("\r\n", "\n").split("\n")
    # `declined` checked the ending: a line end, then the declined line.
    lines = lines[:-2]
    if lines and _PROMPT.fullmatch(lines[-1]):
        lines = lines[:-1]
    while lines and not lines[-1].strip():
        lines = lines[:-1]
    return tuple(lines)


def _marked_offer(leaf: _Leaf, run: _Run) -> _Offer:
    """Whether the plan run ended with its shape's marker. Anything that is
    not the marker offers nothing: for the dry-run and doctor shapes an exit
    other than 0 (a refusal, exit 3, included) or output that is not one
    whole JSON object; for the declined shape anything but exit 1 ended by
    `_confirm`'s line with a report that names a well-formed pin."""
    if leaf.confirm == _SHAPE_DECLINED:
        return _declined_offer(leaf, run.declined())
    report = run.report()
    if report is None:
        return _Offer(False)
    if leaf.confirm == _SHAPE_DRY_RUN:
        if report.get("dry_run") is not True:
            return _Offer(False)
        return _Offer(True, _dry_run_note(leaf, report))
    if leaf.confirm == _SHAPE_DOCTOR:
        first = report.get("first_run")
        if not isinstance(first, Mapping) or first.get("outcome") != "not_asked":
            return _Offer(False)
        chosen = first.get("chosen")
        if isinstance(chosen, str) and chosen:
            return _Offer(True, f"Confirm takes a first snapshot of {chosen} into wowlab's store.")
        if chosen is None and "flavor" in leaf.params:
            # Several flavors and none named: a confirmed run would exit 2
            # (`firstrun.run` returns `choose_flavor` under `--yes`).
            return _Offer(
                False,
                "Several flavors are installed: name one in --flavor and run the plan "
                "again to be offered Confirm.",
                "flavor",
            )
    return _Offer(False)


def _declined_offer(leaf: _Leaf, report: Mapping[str, Any] | None) -> _Offer:
    """A declined plan (`undo`, `sv merge`): offered only when its report
    names the pin in the field the CLI exports for it; the UI never confirms
    one of these without `--expect` (§16.1)."""
    if report is None or leaf.pin is None:
        return _Offer(False)
    parts = [report.get(field) for field in leaf.pin]
    if not all(isinstance(p, str) and _PIN.fullmatch(p) for p in parts):
        return _Offer(False)
    pin = _PIN_JOIN.join(str(p) for p in parts)
    check = _PIN_CHECKS.get(
        leaf.pin, "if that no longer matches by then, it is refused (exit 3) and nothing is changed"
    )
    return _Offer(
        True,
        f"Confirm runs it with --yes and --expect {pin}: {check}.",
        pin=pin,
    )


# What `--expect` checks, by the report fields its pin is read from, in the
# words the offer uses: exactly what the CLI compares, nothing more. `sv
# merge` pins its target and the bytes it would write, so a source that
# changed after the plan is refused too (M13-74).
_PIN_CHECKS: Mapping[tuple[str, ...], str] = {
    ("undone",): (
        "if another change has been journaled since this plan, it is refused (exit 3) and "
        "nothing is undone"
    ),
    ("target_sha256", "merged_sha256"): (
        "if the target file has changed by then, or what it merges from has and it would "
        "write other bytes than this plan, it is refused (exit 3) and nothing is written"
    ),
    # `crew rate` and `crew note` (§20.3, M19-06): the crew book's file as
    # read, and the bytes the change would write; since M20-02 also the
    # player's row in wowlab's crew database as read, for a player only it
    # keeps (§21.3, "Writing").
    ("target_sha256", "written_sha256", "row_sha256"): (
        "if the crew book's file has changed by then, or the change would write other bytes "
        "than this plan, or the player's rating or note in wowlab's crew database has changed, "
        "it is refused (exit 3) and nothing is written"
    ),
    # `crew send` (M22-04): WowLab.lua as read, and the bytes the
    # records would write.
    ("target_sha256", "written_sha256"): (
        "if WowLab.lua has changed by then, or the records would now be other bytes than "
        "this plan's, it is refused (exit 3) and nothing is written"
    ),
    # A held `crew sync` (M22-07): WowLab.lua as read, and the counts of
    # the plan shown. It writes only wowlab's own crew database.
    ("target_sha256", "plan_sha256"): (
        "if WowLab.lua has changed by then, or the sync would now change other counts than "
        "this plan's, it is refused (exit 3) and nothing is synced"
    ),
    # `addons install` (M25-25): the archive and the plan (every file it
    # writes or deletes, with the SHA-256 each holds before and after).
    ("archive_sha256", "plan_sha256"): (
        "if the archive or any file the plan changes or leaves alone has changed by then, it "
        "is refused (exit 3) and nothing is written"
    ),
    # `addons update` (M25-25): the plan, which names every archive.
    ("plan_sha256",): (
        "if a release or any file the plan changes or leaves alone has changed by then, it "
        "is refused (exit 3) and nothing is written"
    ),
    # `crew forget`: the same for the file and for the game's backup of it,
    # pinned even when the backup is left alone or there is none.
    ("target_sha256", "written_sha256", "backup_sha256", "backup_written_sha256"): (
        "if the crew book's file or the game's backup of it has changed by then, or the "
        "forget would write other bytes than this plan, it is refused (exit 3) and nothing "
        "is written"
    ),
}

# The sentence beside a confirmed run that was killed (its time limit or its
# output cap) before it ended. M14-03 decides this case (§16.1): a `guard`
# transaction cannot roll back in a process that was killed, but the lock is
# the OS's and goes with the process, the journal record is written before
# the first change, and the snapshot taken before it holds every file. The
# plan's header says a record's state in `cli._journal_state_words`' words
# (M16-86); "did not finish" is that function's text for `open`, written
# out because this module imports `cli` only inside functions.
_KILLED_NOTE = (
    "It was stopped before it finished, so it may have changed some files and not others. "
    "A change through the write gate releases its lock when its process ends, and the "
    "snapshot it took before its first change holds every file as it was: show the plan of "
    "undo, and if the record it names is this command's and says it did not finish, "
    "Confirm there puts back what it changed."
)
# The same for a leaf of the step that changes only wowlab's own store and
# never goes through the write gate: it takes no pre-write snapshot and
# journals nothing, so there is nothing to undo.
_KILLED_STORE_NOTE = (
    "It was stopped before it finished. It changes only wowlab's own store, never your "
    "game files, and its lock was released when its process ended: run it again."
)
# The leaves of the step whose confirmed run writes only the store (§16.1:
# `snap gc` removes unreferenced objects, `doctor --yes` takes a first
# snapshot), and those that write only wowlab's own list of saved links
# (`char link set` and `forget`, M21-03; `_KILLED_LINKS_NOTE`), and a held
# `crew sync`, which writes only wowlab's own crew database (M22-07;
# `_KILLED_CREWDB_NOTE`). Any other leaf of the step gets `_KILLED_NOTE`.
_LINKS_ONLY: frozenset[tuple[str, ...]] = frozenset(
    {("char", "link", "set"), ("char", "link", "forget")}
)
# M25-15: `char note set` and `clear` write only wowlab's own notes file,
# replaced whole (`_KILLED_NOTES_NOTE`).
_NOTES_ONLY: frozenset[tuple[str, ...]] = frozenset(
    {("char", "note", "set"), ("char", "note", "clear")}
)
# A held `crew sync` writes in one SQLite transaction, so a run killed before
# it ends wrote none of it.
_CREWDB_ONLY: frozenset[tuple[str, ...]] = frozenset({("crew", "sync")})
# M25-48: the practice sessions and goals, wowlab's own practice.json,
# replaced whole as links.json is (`_KILLED_PRACTICE_NOTE`).
_PRACTICE_ONLY: frozenset[tuple[str, ...]] = frozenset(
    {
        ("log", "practice-save"),
        ("log", "practice-goal", "set"),
        ("log", "practice-goal", "remove"),
    }
)
_STORE_ONLY: frozenset[tuple[str, ...]] = (
    frozenset({("snap", "gc"), _DOCTOR}) | _LINKS_ONLY | _NOTES_ONLY | _CREWDB_ONLY | _PRACTICE_ONLY
)
_KILLED_CREWDB_NOTE = (
    "It was stopped before it finished. It changes only wowlab's own crew database, never "
    "your game files, and a sync is written whole or not at all: run it again."
)
_KILLED_LINKS_NOTE = (
    "It was stopped before it finished. It changes only wowlab's own list of your links, "
    "never your game files, and that file is replaced whole or not at all: run it again."
)
_KILLED_NOTES_NOTE = (
    "It was stopped before it finished. It changes only wowlab's own file of your notes, "
    "never your game files, and that file is replaced whole or not at all: run it again."
)
_KILLED_PRACTICE_NOTE = (
    "It was stopped before it finished. It changes only wowlab's own file of your practice "
    "sessions and goals, never your game files, and that file is replaced whole or not at "
    "all: run it again."
)


def _confirmed_note(leaf: _Leaf, run: _Run) -> str | None:
    """The sentence beside a confirmed run (§16.1): the journal record it
    made and the `wowlab undo` hint, when its report names one; what to do
    when it was killed, by whether it writes the install; else nothing
    (`snap gc` and `doctor` make no record, and a refusal is shown as the
    CLI printed it)."""
    if run.timed_out or run.truncated:
        if leaf.path in _LINKS_ONLY:
            return _KILLED_LINKS_NOTE
        if leaf.path in _NOTES_ONLY:
            return _KILLED_NOTES_NOTE
        if leaf.path in _PRACTICE_ONLY:
            return _KILLED_PRACTICE_NOTE
        if leaf.path in _CREWDB_ONLY:
            return _KILLED_CREWDB_NOTE
        return _KILLED_STORE_NOTE if leaf.path in _STORE_ONLY else _KILLED_NOTE
    report = run.report()
    record = report.get("transaction") if report is not None else None
    if isinstance(record, str) and _PIN.fullmatch(record):
        return f"Journaled as {record}. `wowlab undo` reverses it."
    return None


def _dry_run_note(leaf: _Leaf, report: Mapping[str, Any]) -> str | None:
    """The sentence beside a dry-run plan, from its report. `snap gc`: what
    it found to remove, or that there is nothing; Confirm is offered either
    way (a confirmed run that finds nothing changes nothing)."""
    if leaf.path == ("snap", "gc"):
        found = report.get("unreferenced")
        if isinstance(found, list) and not found:
            return "Nothing to remove. Confirm runs it anyway, and it changes nothing."
        if isinstance(found, list):
            return (
                f"{len(found)} stored object(s) nothing keeps. Confirm removes what "
                "nothing keeps when it runs; a snapshot taken meanwhile keeps its own."
            )
    return None


@functools.cache
def _exit_words() -> Mapping[int, str]:
    """The CLI's exit codes in words (§18.1 item 7): what the page shows
    instead of a number."""
    from wowlab_core import cli

    return {
        cli.EXIT_OK: "Done",
        cli.EXIT_ERROR: "Failed",
        cli.EXIT_USAGE: "Missing or invalid input",
        cli.EXIT_REFUSED: "Refused",
    }


def _outcome(run: _Run, stage: str | None, marked: bool = False) -> dict[str, object]:
    """How one run ended, as the one sentence the page's status line shows,
    and whether it is an alert (§18.1 item 7, M16-21). Only a plan run that
    ended with its shape's marker is called a plan, and it is never an
    alert (the declined shape's marker is exit 1); every other run is named
    by its exit code in words, a confirmed one after "After Confirm:". A
    run the server stopped (its time limit, or its output reaching the size
    limit) is named by that stop and never by its exit code, which is the
    kill's and not the CLI's; it is an alert."""
    if run.timed_out:
        text, alert = "Stopped at its time limit before it finished.", True
    elif run.truncated:
        text, alert = "Stopped when its output reached the size limit, before it finished.", True
    elif stage == "plan" and marked:
        text, alert = "Plan only: nothing was changed.", False
    else:
        word = _exit_words().get(run.exit_code)
        if word is None:
            text = f"Ended with exit code {run.exit_code}."
        else:
            text = f"{word} (exit code {run.exit_code})."
        alert = run.exit_code != 0
    if stage == "confirmed":
        text = f"After Confirm: {text}"
    return {"text": text, "alert": alert}


def _confirm_label(leaf: _Leaf) -> str:
    """Confirm's text, which is its accessible name: the action it takes,
    as the status line names it while it runs (`--yes`)."""
    return "Confirm: run wowlab " + " ".join(leaf.path) + " --yes"


_KILL = getattr(signal, "SIGKILL", signal.SIGTERM)


class _Tree:
    """How a run is started so that it and everything it starts can be
    killed together, without listing processes.

    `kill` is called at exactly three points: when the run passes its
    timeout, when its output reaches the cap, and when the server closes
    while the run is in progress. It is always called before the run is
    reaped.

    POSIX: the run leads a new session and process group
    (`start_new_session`). `kill` signals that group while the run's
    unreaped pid still holds the group id. A descendant that calls `setsid`
    itself leaves the group and is not killed. After a run exits on its own,
    nothing is signalled, because the group id is no longer reserved. Any
    descendant still running then outlives the run, and that is a known
    residual. The `wowlab` CLI never forks, and none of the offered commands
    starts a process.

    Windows: the run is created suspended and resumed inside a Job Object
    (`_winjob`) that kills everything in it when terminated or closed;
    `end` closes it after every run, so nothing the run started outlives
    it."""

    def __init__(self) -> None:
        self.job: _winjob.Job | None = None

    def popen_kwargs(self) -> dict[str, Any]:
        if os.name == "posix":
            return {"start_new_session": True}
        self.job = _winjob.Job()
        flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) | _winjob.CREATE_SUSPENDED
        return {"creationflags": flags}

    def started(self, process: subprocess.Popen[bytes]) -> None:
        if self.job is not None:
            self.job.adopt(process)

    def kill(self, process: subprocess.Popen[bytes]) -> None:
        """Kill the run and its descendants. Call only before it is reaped."""
        if self.job is not None:
            self.job.terminate()
        elif sys.platform != "win32" and process.returncode is None:
            with contextlib.suppress(OSError):
                os.killpg(process.pid, _KILL)
        with contextlib.suppress(OSError):
            process.kill()

    def end(self) -> None:
        if self.job is not None:
            self.job.close()
            self.job = None


# ─── the server ──────────────────────────────────────────────────────────────


def _positive_seconds(value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError("timeout_s must be a number of seconds")
    seconds = float(value)
    if not math.isfinite(seconds) or seconds <= 0:
        raise ValueError("timeout_s must be finite and above zero")
    return seconds


def _positive_bytes(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError("output_cap_bytes must be an int")
    if value <= 0:
        raise ValueError("output_cap_bytes must be above zero")
    return value


def _link_origins() -> dict[str, str]:
    """The outside origins the page may link to, by site key (M21-03): the
    shipped `link_sites.toml`'s `[sites]`, never the player's files. The
    page draws an outside link only when its address is https: and its
    origin is exactly the one listed for the site it names. A file that
    cannot be used gives none, so the page draws no outside link at all."""
    from wowlab_core import links

    try:
        return links.origins()
    except links.LinkSitesError:
        return {}


def _image_origins() -> dict[str, str]:
    """The picture origins by kind (M22-10, ADR-0040 (1)): Wowhead's icon
    CDN and Blizzard's render host, the only names `img-src` adds to the
    server itself. The page shows a picture only when its address is https:
    with exactly the origin listed for its kind."""
    from wowlab_core import pictures

    return dict(pictures.ORIGINS)


# The linked sites' icons (ADR-0045, M25-05): `site_icons/` in this package.
_SITE_ICON_PREFIX = "/site-icon/"
_SITE_ICON_ROUTE = re.compile(r"/site-icon/([a-z]{1,32})\.(png|ico)")
_SITE_ICON_TYPES: dict[str, str] = {"png": "image/png", "ico": "image/x-icon"}
SITE_ICON_MAX_BYTES = 16 * 1024


@functools.cache
def _site_icons() -> dict[str, tuple[str, str]]:
    """Each site that has a shipped icon -> (its route path, its type): a
    key of `link_sites.toml`'s [sites] that `site_icons/icons.toml` gives a
    file of a listed type, whose extension matches that type. A table that
    cannot be read gives none, so every button shows the neutral glyph."""
    import tomllib

    try:
        text = (importlib.resources.files(__name__) / "site_icons" / "icons.toml").read_text(
            encoding="utf-8"
        )
        table = tomllib.loads(text).get("icons", {})
    except (OSError, ValueError):
        return {}
    sites = _link_origins()
    found: dict[str, tuple[str, str]] = {}
    for site, row in table.items() if isinstance(table, dict) else ():
        if site not in sites or not isinstance(row, dict):
            continue
        name, kind = row.get("file"), row.get("type")
        path = f"{_SITE_ICON_PREFIX}{name}"
        matched = _SITE_ICON_ROUTE.fullmatch(path) if isinstance(name, str) else None
        if matched is None or matched.group(1) != site:
            continue
        if _SITE_ICON_TYPES[matched.group(2)] != kind:
            continue
        found[site] = (path, kind)
    return found


def _site_icon(path: str) -> tuple[bytes, str] | None:
    """The shipped icon at a route path, and its type; None for a path no
    shipped icon has, or a file that is gone or over the size bound."""
    for listed, kind in _site_icons().values():
        if listed != path:
            continue
        name = path.removeprefix(_SITE_ICON_PREFIX)
        try:
            data = (importlib.resources.files(__name__) / "site_icons" / name).read_bytes()
        except OSError:
            return None
        return (data, kind) if len(data) <= SITE_ICON_MAX_BYTES else None
    return None


def _commands_body(leaves: Mapping[tuple[str, ...], _Leaf]) -> bytes:
    """The `/api/commands` body. The home folder is data from the machine,
    like a file name: escaped as a run's output is. `<`, `>` and `&` occur
    only inside JSON strings, so translating the whole document is safe.
    `link_origins` is the page's allowlist of outside origins (M21-03),
    `image_origins` that of the picture hosts (M22-10), `site_icons` each
    shipped site icon's path by site (M25-05)."""
    return (
        json.dumps(
            {
                "commands": [_describe(leaf) for leaf in leaves.values()],
                "home": _home(),
                "sep": os.sep,
                "link_origins": _link_origins(),
                "image_origins": _image_origins(),
                "site_icons": {site: path for site, (path, _) in _site_icons().items()},
            },
            ensure_ascii=True,
        )
        .translate(_JSON_EXTRA_ESCAPES)
        .encode("ascii")
    )


def _linger(sock: socket.socket) -> None:
    """Read and discard from `sock` until the peer closes, `_LINGER_S`
    passes or `_LINGER_BYTES` were read, whichever comes first."""
    deadline = time.monotonic() + _LINGER_S
    seen = 0
    try:
        while seen <= _LINGER_BYTES:
            left = deadline - time.monotonic()
            if left <= 0:
                return
            sock.settimeout(left)
            chunk = sock.recv(_READ_CHUNK)
            if not chunk:
                return
            seen += len(chunk)
    except OSError:
        return


def _feed(pipe: IO[bytes], data: bytes) -> None:
    """Write `data` to a run's standard input, then close it. A run that
    ended or was killed first closes the pipe: the write stops there."""
    try:
        pipe.write(data)
    except OSError:
        pass
    finally:
        with contextlib.suppress(OSError):
            pipe.close()


def _art_add_params(query: str) -> dict[str, object]:
    """The `art add` parameters of a `POST /api/art/add` query: `slot`, one
    of the art store's slots, and `character`, `account` and `flavor` as
    the art picker names them, each at most once, as text of at most
    `_ART_ADD_TEXT_MAX` characters with no control character; `token` may
    be there too and is not a parameter. The picture is always `-`, the
    body; anything else answers 400 `bad_request`."""
    from wowlab_core.artstore import Slot

    try:
        pairs = urllib.parse.parse_qsl(
            query, keep_blank_values=True, strict_parsing=bool(query), max_num_fields=8
        )
    except ValueError:
        raise _RefusedError(400, "bad_request") from None
    params: dict[str, object] = {"image": "-"}
    for name, value in pairs:
        if name == "token":
            continue
        if name not in _ART_ADD_FIELDS or name in params:
            raise _RefusedError(400, "bad_request")
        if not value or len(value) > _ART_ADD_TEXT_MAX or value.startswith("-"):
            raise _RefusedError(400, "bad_request")
        if any(ord(ch) < 0x20 or 0x7F <= ord(ch) < 0xA0 for ch in value):
            raise _RefusedError(400, "bad_request")
        params[name] = value
    if params.get("slot") not in get_args(Slot):
        raise _RefusedError(400, "bad_request")
    return params


class UiServer(http.server.ThreadingHTTPServer):
    """The `wowlab ui` server. Built by `make_server`, bound and not yet
    serving."""

    daemon_threads = True
    # The listen backlog: connections the system completes before the serve
    # loop accepts them. `socketserver`'s default is 5. A browser opens
    # several at once, and each lingering close holds a handler thread, so
    # when the serve loop is slow to be scheduled (a loaded machine) a sixth
    # connection was reset or refused by the system, never reaching the
    # server (M18-16). The system caps this at its own maximum.
    request_queue_size = socket.SOMAXCONN
    token: str
    boot: str
    url: str
    wowlab_argv: Sequence[str]

    def __init__(
        self,
        leaves: Mapping[tuple[str, ...], _Leaf],
        wowlab_argv: Sequence[str],
        timeout_s: float,
        output_cap_bytes: int,
    ) -> None:
        self.leaves = leaves
        self.wowlab_argv = tuple(wowlab_argv)
        self.timeout_s = timeout_s
        self.output_cap_bytes = output_cap_bytes
        # The keys, in memory only, so they end with this process (M16-113):
        # the session key every request but the shell's carries, and the boot
        # key the opened URL carries, which opens only the shell (with the
        # session key in it) and is never spent.
        self.token = secrets.token_urlsafe(32)
        self.boot = secrets.token_urlsafe(32)
        self._runs_lock = threading.Lock()
        self._runs: set[int] = set()
        self._closing = threading.Event()
        self._idle = threading.Condition(self._runs_lock)
        self._slots = threading.BoundedSemaphore(MAX_CONCURRENT_RUNS)
        # M24-04: one `art fill` at a time, held for the whole run.
        self._art_fill = threading.Lock()
        # Confirm tokens not yet spent: token -> (the plan argv it was minted
        # for, the confirmed argv it runs). In memory only, so they expire
        # with the server.
        self._confirms: collections.OrderedDict[str, tuple[tuple[str, ...], tuple[str, ...]]]
        self._confirms = collections.OrderedDict()
        self._confirms_lock = threading.Lock()
        # The Live view's watcher (M22-05): what it learned of the newest
        # combat log, in memory only.
        self._watcher: Any = None
        self._watcher_lock = threading.Lock()
        # M22-22: the game's map table each version read for the Live view,
        # kept once read (a missing or unreadable one is looked for again).
        self._map_tables: dict[str, Any] = {}
        super().__init__((_LOOPBACK, 0), _Handler)
        self.port = int(self.server_address[1])
        self.url = f"http://{_LOOPBACK}:{self.port}/?boot={self.boot}"
        self.hosts = frozenset({f"{_LOOPBACK}:{self.port}", f"localhost:{self.port}"})
        self.commands_body = _commands_body(leaves)

    @override
    def server_bind(self) -> None:
        """Bind without `HTTPServer.server_bind`'s `socket.getfqdn()`, a
        name lookup that can stall startup."""
        socketserver.TCPServer.server_bind(self)
        self.server_name = _LOOPBACK
        self.server_port = int(self.server_address[1])

    @override
    def shutdown_request(self, request: Any) -> None:
        """End the connection with a lingering close: send FIN after the
        reply, then read and discard what the client still sends until it
        closes, bounded by `_LINGER_S` and `_LINGER_BYTES`, and only then
        close. A refusal answers before the body is read; closing a socket
        that still receives request bytes sends RST, and on Windows an RST
        discards the reply the client has not read yet. What is drained is
        never parsed or kept."""
        try:
            request.shutdown(socket.SHUT_WR)
        except OSError:
            pass
        else:
            _linger(request)
        self.close_request(request)

    @override
    def handle_error(self, request: Any, client_address: Any) -> None:
        """Print nothing: the default prints a traceback that can hold the
        request line, and with it the token."""

    @override
    def server_close(self) -> None:
        """Stop accepting, then kill every run in progress with its whole
        tree and wait (bounded) for them to end."""
        self._closing.set()
        with self._confirms_lock:
            self._confirms.clear()
        super().server_close()
        deadline = time.monotonic() + _CLOSE_WAIT_S
        with self._idle:
            while self._runs and time.monotonic() < deadline:
                self._idle.wait(_POLL_S)

    def live_body(self, flavor: str | None) -> bytes:
        """The `/api/live` body: one poll of the Live view's watcher
        (`live.Watcher`) on the install wowlab finds by itself, as the CLI
        finds it with no `--root`. `flavor` names one of its flavor folders
        exactly, never a path; with none named, the only one, or with
        several the one whose SavedVariables were written last. Reads only;
        an install not found answers `found: false` with the sentence the
        page shows."""
        from wowlab_core import install, live
        from wowlab_core.errors import WowlabError

        with self._watcher_lock:
            if self._watcher is None:
                self._watcher = live.Watcher()
            watcher: live.Watcher = self._watcher
        payload: dict[str, object] = {"found": False, "poll_seconds": live.POLL_SECONDS}
        try:
            inst = install.discover()
        except (WowlabError, OSError):
            payload["words"] = _LIVE_NO_INSTALL
            return _live_json(payload)
        flavors = list(inst.flavors)
        if flavor is not None:
            flavors = [f for f in flavors if f.folder == flavor]
            if not flavors:
                raise _RefusedError(400, "bad_request")
        if not flavors:
            payload["words"] = _LIVE_NO_INSTALL
            return _live_json(payload)
        chosen = flavors[0]
        if len(flavors) > 1:
            chosen = max(flavors, key=lambda f: live.saved_watch(f.path).newest_ns or 0)
        table = self._map_table_for(chosen.version)
        watch = watcher.poll(
            chosen.path,
            chosen.folder,
            maps=table.usable(),
            map_table=table.state,
            map_words=_live_map_words(table),
        )
        payload.update(found=True, watch=watch.model_dump(mode="json"))
        return _live_json(payload)

    def _map_table_for(self, version: str | None) -> Any:
        """The game's map table for `version` (`maptable.load`, read-only,
        never fetched), kept once read."""
        from wowlab_core import maptable

        with self._watcher_lock:
            held = self._map_tables.get(version or "")
        if held is not None:
            return held
        table = maptable.load(version)
        if table.state == "read" and version is not None:
            with self._watcher_lock:
                self._map_tables[version] = table
        return table

    def booted_shell(self) -> bytes:
        """The shell served for the boot key: the page shell with the session
        key in a `<meta>` element the page reads once and removes."""
        page = _shell()[0]
        marker = b'<meta charset="utf-8">'
        if page.count(marker) != 1:
            raise RuntimeError("the page shell has no single charset element")
        key = self.token.encode("ascii")  # token_urlsafe: nothing to escape
        return page.replace(marker, marker + b'\n<meta id="wowlab-session" content="' + key + b'">')

    def run(self, argv: list[str]) -> _Run:
        """One run of `wowlab` with `argv`, bounded in time and output."""
        with self._slot():
            return self._start(argv)

    @contextlib.contextmanager
    def _slot(self) -> Iterator[None]:
        if not self._slots.acquire(blocking=False):
            raise _RefusedError(503, "busy")
        try:
            yield
        finally:
            self._slots.release()

    @contextlib.contextmanager
    def _one_art_fill(self, leaf: _Leaf) -> Iterator[None]:
        """For `art fill`, the one fill lock, or 503 `art_fill_running`
        while another fill holds it; nothing for any other leaf."""
        if leaf.path != _ART_FILL:
            yield
            return
        if not self._art_fill.acquire(blocking=False):
            raise _RefusedError(503, "art_fill_running")
        try:
            yield
        finally:
            self._art_fill.release()

    def run_leaf(self, leaf: _Leaf, params: Mapping[str, object], token: str | None) -> _Run:
        """One request's run. With no token, the leaf's own run, or its plan
        run for a leaf of the confirm step, which mints a token only when it
        ends with its shape's marker. With a token, the confirmed run that
        token was minted for, and only when this request's plan argv is the
        one it was minted for; else 403 `confirm`, and nothing runs."""
        if token is None:
            built = _build(leaf, params)
            plan = built.plan()
            with self._one_art_fill(leaf):
                run = self.run(plan)
            if leaf.confirm is None:
                run.outcome = _outcome(run, None)
                return run
            offer = _offer(leaf, run, self.output_cap_bytes)
            # The confirmed argv is made here, from the plan's own report
            # (its pin), never from the request that confirms it.
            minted = self._mint(plan, built.confirmed(offer.pin)) if offer.marked else None
            run.confirm = {
                "stage": "plan",
                "token": minted,
                "note": offer.note,
                "needs": offer.needs,
                "plan_lines": list(offer.plan_lines),
                "label": _confirm_label(leaf) if minted is not None else None,
            }
            run.outcome = _outcome(run, "plan", offer.marked)
            return run
        # The slot first, so that a busy server does not spend a token.
        with self._slot():
            bound = self._spend(token)
            if bound is None:
                raise _RefusedError(403, _CONFIRM_REFUSED)
            if leaf.confirm is None:
                # An excluded leaf is refused as it is without a token.
                code = "excluded" if leaf.excluded is not None else _CONFIRM_REFUSED
                raise _RefusedError(403, code)
            shown, confirmed = bound
            if tuple(_build(leaf, params).plan()) != shown:
                raise _RefusedError(403, _CONFIRM_REFUSED)
            run = self._start(list(confirmed))
        run.confirm = {
            "stage": "confirmed",
            "token": None,
            "note": _confirmed_note(leaf, run),
            "needs": None,
            "plan_lines": [],
            "label": None,
        }
        run.outcome = _outcome(run, "confirmed")
        return run

    def run_art_add(self, params: Mapping[str, object], picture: bytes) -> _Run:
        """`POST /api/art/add`'s run (ADR-0046 (2), M25-04): `art add -`
        with the request's checked parameters, its argv built as any leaf's
        (`_build`, `--json` added), and `picture` as its standard input. The
        leaf is excluded from `/api/run`, which could name a file; here the
        picture is always `-`. The command sniffs, stores and pins; the
        server writes nothing."""
        leaf = self.leaves.get(_ART_ADD_LEAF)
        if leaf is None:
            raise _RefusedError(404, "not_found")
        argv = _build(dataclasses.replace(leaf, excluded=None), params).plan()
        with self._slot():
            run = self._start(argv, stdin=picture)
        run.outcome = _outcome(run, None)
        return run

    def _mint(self, plan: Sequence[str], confirmed: Sequence[str]) -> str:
        """A one-time token for `confirmed`, bound to the plan it was shown as."""
        token = secrets.token_urlsafe(32)
        with self._confirms_lock:
            self._confirms[token] = (tuple(plan), tuple(confirmed))
            while len(self._confirms) > MAX_PENDING_CONFIRMS:
                self._confirms.popitem(last=False)
        return token

    def _spend(self, token: str) -> tuple[tuple[str, ...], tuple[str, ...]] | None:
        """The argvs a token was minted for, forgotten as they are read: a
        token is spent the first time it is presented, matched or not."""
        with self._confirms_lock:
            return self._confirms.pop(token, None)

    def _start(self, argv: list[str], stdin: bytes | None = None) -> _Run:
        """One run. Its standard input is empty, or, for `POST /api/art/add`
        alone, `stdin`: written by a thread of its own, so a run that stops
        reading (or is killed) never holds the server, then closed."""
        capture = _Capture(self.output_cap_bytes)
        tree = _Tree()
        env = dict(os.environ)
        env["PYTHONIOENCODING"] = "utf-8"
        try:
            with self._runs_lock:
                if self._closing.is_set():
                    raise _RefusedError(503, "closing")
                # stdin is a pipe whose writing end is closed at once: the
                # run reads end of file and is not a terminal on every
                # platform. DEVNULL is not enough: on Windows the NUL device
                # is a character device, and `isatty()` is True for it, so a
                # command that asks only at a terminal would think it could.
                try:
                    process = subprocess.Popen(
                        [*self.wowlab_argv, *argv],
                        stdin=subprocess.PIPE,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE,
                        env=env,
                        shell=False,
                        **tree.popen_kwargs(),
                    )
                except OSError as exc:
                    raise _RefusedError(*_not_started(exc)) from None
                assert process.stdin is not None
                if stdin is None:
                    with contextlib.suppress(OSError):
                        process.stdin.close()
                else:
                    threading.Thread(target=_feed, args=(process.stdin, stdin), daemon=True).start()
                self._runs.add(process.pid)
            try:
                tree.started(process)
                return self._watch(process, tree, capture)
            finally:
                with self._idle:
                    self._runs.discard(process.pid)
                    self._idle.notify_all()
        finally:
            tree.end()

    def _watch(self, process: subprocess.Popen[bytes], tree: _Tree, capture: _Capture) -> _Run:
        assert process.stdout is not None and process.stderr is not None
        readers = [
            threading.Thread(target=capture.pump, args=(process.stdout, "stdout"), daemon=True),
            threading.Thread(target=capture.pump, args=(process.stderr, "stderr"), daemon=True),
        ]
        for reader in readers:
            reader.start()
        deadline = time.monotonic() + self.timeout_s
        timed_out = False
        ended = False
        while True:
            try:
                process.wait(_POLL_S)
                ended = True
                break
            except subprocess.TimeoutExpired:
                pass
            if capture.full.is_set() or self._closing.is_set():
                break
            if time.monotonic() >= deadline:
                timed_out = True
                break
        if not ended:
            # Not reaped yet, so its pid and process group are still its own.
            tree.kill(process)
            process.wait()
        # Windows: whatever the run left behind dies with its job here.
        tree.end()
        for reader in readers:
            reader.join(_DRAIN_GRACE_S)
        if not any(reader.is_alive() for reader in readers):
            process.stdout.close()
            process.stderr.close()
        # A reader still alive here means a descendant still holds the pipe
        # (POSIX: one left behind by a run that exited on its own, or one
        # that called `setsid`). The reader is abandoned and stops reading
        # at the cap.
        return _Run(
            exit_code=int(process.returncode),
            stdout=capture.body("stdout"),
            stderr=capture.body("stderr"),
            timed_out=timed_out,
            truncated=capture.truncated,
        )


# ─── requests ────────────────────────────────────────────────────────────────

_DIGITS = re.compile(r"[0-9]+")
# The one route that reads a file: the page `looks page` wrote (M14-04).
_LOOKS_PAGE = "/api/looks-page"
# The Live view's poll (M22-05): file times and the newest combat log's
# zone lines, read in this process; no request names a file.
_LIVE = "/api/live"
# The paperdoll's 3D model (M25-43): the `.glb` `char model` wrote for one
# character, at the path the server builds from the query's folder names.
_CHAR_MODEL = "/api/char-model"
# Its facts file (`char model`'s `CharModelFacts`), by the same query.
_CHAR_MODEL_FACTS = "/api/char-model-facts"
_MAX_CHAR_FACTS_BYTES = 64 * 1024
# How much of the model is copied to the socket at a time.
_COPY_CHUNK = 1024 * 1024
_CHAR_MODEL_NAMES = ("account", "realm", "character")
_CHAR_MODEL_FIELDS = frozenset({"token", "flavor", *_CHAR_MODEL_NAMES})
# The art route (M23-09, ADR-0041 (4)): one image of the art store, named by
# its hash and the extension of its recorded kind; it needs no session key.
_ART_PREFIX = "/api/art/"
_ART_ROUTE = re.compile(r"/api/art/([0-9a-f]{64})\.(png|jpg|webp)")
# The one route that passes a body to a command (M25-04, ADR-0046 (2)).
_ART_ADD = "/api/art/add"
# An image's recorded kind -> its Content-Type.
_ART_TYPES: dict[str, str] = {"png": "image/png", "jpeg": "image/jpeg", "webp": "image/webp"}


def _live_map_words(table: Any) -> str | None:
    """What the Live view says when the game's map table was not read
    (M22-22): the open world is then told by the zone line alone."""
    if table.state == "read":
        return None
    if table.state == "missing":
        return (
            "The game's map table is not downloaded, so a dungeon, raid or battleground whose "
            "zone line looks like the open world's may be shown as the open world. Download it "
            "from the Crew tab."
        )
    if table.state == "unreadable":
        return (
            "The game's map table is downloaded but cannot be read, so a dungeon, raid or "
            "battleground whose zone line looks like the open world's may be shown as the open "
            "world."
        )
    return (
        "wowlab cannot tell this game's version, so a dungeon, raid or battleground whose zone "
        "line looks like the open world's may be shown as the open world."
    )


_LIVE_NO_INSTALL = (
    "wowlab found no game folder to watch. Set WOWLAB_WOW_ROOT to it and start wowlab ui again."
)


def _char_model_target(
    account: str, realm: str, character: str, flavor: str | None
) -> tuple[Path, Path]:
    """Where `char model` wrote one character's model (M25-43), and its
    build folder: the path the server builds, never one a request names.
    The install is the one wowlab finds by itself; `flavor` names one of its
    flavor folders exactly (else 400), and with none named it must have one.
    The build folder is that flavor's product and version
    (`cascfiles.character_path`, which checks each folder name), so another
    build's model is never served (L5). The character's folder must be in
    the install. Anything else is 404 `not_found`. Reads only."""
    from wowlab_core import cascfiles, install
    from wowlab_core.errors import WowlabError

    try:
        inst = install.discover()
    except (WowlabError, OSError):
        raise _RefusedError(404, "not_found") from None
    flavors = list(inst.flavors)
    if flavor is not None:
        flavors = [f for f in flavors if f.folder == flavor]
        if not flavors:
            raise _RefusedError(400, "bad_request")
    if len(flavors) != 1:
        raise _RefusedError(400, "bad_request") if flavors else _RefusedError(404, "not_found")
    chosen = flavors[0]
    version = (chosen.version or "").strip()
    try:
        target = cascfiles.character_path(chosen.product, version, account, realm, character)
        folder = cascfiles.build_dir(chosen.product, version)
    except cascfiles.CascOutError:
        raise _RefusedError(404, "not_found") from None
    try:
        held = os.lstat(chosen.path / "WTF" / "Account" / account / realm / character)
    except (OSError, ValueError):
        raise _RefusedError(404, "not_found") from None
    if not stat.S_ISDIR(held.st_mode):
        raise _RefusedError(404, "not_found")
    return target, folder


def _char_model_file(
    account: str, realm: str, character: str, flavor: str | None
) -> tuple[IO[bytes], int]:
    """The paperdoll's model (M25-43), opened by `cascfiles.open_character`
    at `_char_model_target`, with its size; the caller copies and closes
    it. None found is 404 `not_found`."""
    from wowlab_core import cascfiles

    target, folder = _char_model_target(account, realm, character, flavor)
    try:
        opened = cascfiles.open_character(target, folder, MAX_CHAR_MODEL_BYTES)
    except (OSError, ValueError):
        opened = None
    if opened is None:
        raise _RefusedError(404, "not_found")
    return opened


def _char_model_facts(account: str, realm: str, character: str, flavor: str | None) -> bytes:
    """The facts file beside the paperdoll's model (M25-43, `char model`'s
    `CharModelFacts`), read by `cascfiles.read_character_facts` at most
    `_MAX_CHAR_FACTS_BYTES`, and only when it is one JSON object. None found
    is 404 `not_found`."""
    from wowlab_core import cascfiles

    target, folder = _char_model_target(account, realm, character, flavor)
    try:
        data = cascfiles.read_character_facts(
            cascfiles.facts_path(target), folder, _MAX_CHAR_FACTS_BYTES
        )
        parsed = json.loads(data) if data is not None else None
    except (OSError, ValueError, RecursionError):
        parsed = None
    if data is None or not isinstance(parsed, dict):
        raise _RefusedError(404, "not_found")
    return data


def _live_json(payload: Mapping[str, object]) -> bytes:
    """A Live body: escaped as `/api/commands` is, since a zone's name and a
    file's name are data from the machine."""
    return json.dumps(payload, ensure_ascii=True).translate(_JSON_EXTRA_ESCAPES).encode("ascii")


# What `GET /` answers, as plain text, when it carries no session: the player
# reads a sentence, not JSON. It holds no key.
_NO_SESSION = (
    "This page needs the link wowlab ui opened. Open that link again, or, if "
    "wowlab ui was stopped, start it again.\n"
)
# The header the page sends the session key in.
_SESSION_HEADER = "X-Wowlab-Session"
# The page's tab icon, the wowlab mark (M18-11). A browser asks for a tab
# icon with no header of the page's, so this one path, with no query, needs
# no key: it serves only this file, which is template text and holds
# nothing of the install's. Without it the browser asks for `/favicon.ico`
# and is refused, an error on every load.
_ICON = "/favicon.svg"


@functools.cache
def _icon() -> bytes:
    """The tab icon's bytes: `templates/favicon.svg`."""
    return _template("favicon.svg").encode("utf-8")


def _same(given: str, key: str) -> bool:
    """Whether `given` is `key`, compared in constant time."""
    return secrets.compare_digest(given.encode("utf-8", "surrogatepass"), key.encode("ascii"))


class _Handler(http.server.BaseHTTPRequestHandler):
    """One request. Nothing here logs, and no response echoes the request."""

    server: UiServer
    server_version = "wowlab"
    sys_version = ""
    protocol_version = "HTTP/1.0"
    timeout = _SOCKET_TIMEOUT_S
    # Set by `_check` when the boot key opened the shell: it is served with
    # the session key in it.
    _booted = False

    # ── output ──

    @override
    def version_string(self) -> str:
        return self.server_version

    @override
    def log_message(self, format: str, *args: Any) -> None:
        """Nothing is logged: a request line holds the token."""

    @override
    def end_headers(self) -> None:
        self.send_header("Content-Security-Policy", _shell()[1])
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        super().end_headers()

    def _reply(self, status: int, body: bytes, content_type: str) -> None:
        self.close_connection = True
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, status: int, payload: object) -> None:
        body = json.dumps(payload, ensure_ascii=True).encode("ascii")
        self._reply(status, body, "application/json")

    def _error(self, status: int, code: str) -> None:
        self._json(status, {"error": code})

    @override
    def send_error(self, code: int, message: str | None = None, explain: str | None = None) -> None:
        """A bare JSON error. The default page quotes the request line,
        which holds the token."""
        names = {400: "bad_request", 404: "not_found", 408: "timeout", 414: "too_long"}
        self._error(code, names.get(code, "error"))

    # ── checks ──

    def _check(self, shell: bool = False, icon: bool = False, art: bool = False) -> str | None:
        """Host, Origin and the session, in that order; the refusal code, or
        None. With `shell` (`GET` and `HEAD` of `/`), no query at all passes
        (the shell holds no key), and so does a query that is exactly one
        `boot` field holding the boot key (the shell is served with the
        session key in it). With `icon` (`GET` and `HEAD` of the tab icon),
        no query at all passes, and nothing else does without the key. With
        `art` (`GET` and `HEAD` of an art image's, a site icon's or a
        three.js file's path), the key is never asked for: the route answers
        any query with 400 itself."""
        hosts = self.headers.get_all("Host") or []
        if len(hosts) != 1 or hosts[0] not in self.server.hosts:
            return "host"
        origins = self.headers.get_all("Origin")
        if origins is not None and (len(origins) != 1 or origins[0] != "http://" + hosts[0]):
            return "origin"
        if art:
            return None
        query = self.path.partition("?")[2].partition("#")[0]
        if (shell or icon) and not query and "?" not in self.path.partition("#")[0]:
            return None
        try:
            pairs = urllib.parse.parse_qsl(query, keep_blank_values=True, max_num_fields=32)
        except ValueError:
            return "token"
        if shell and len(pairs) == 1 and pairs[0][0] == "boot":
            if not _same(pairs[0][1], self.server.boot):
                return "token"
            self._booted = True
            return None
        given = [value for name, value in pairs if name == "token"]
        if not given:
            given = self.headers.get_all(_SESSION_HEADER) or []
        if len(given) != 1 or not _same(given[0], self.server.token):
            return "token"
        return None

    def _route(self) -> str:
        return self.path.partition("?")[0].partition("#")[0]

    def _checked(self) -> str | None:
        """The request's path once it passed the checks, else None (refused).
        The boot key opens only the shell (`GET` and `HEAD` of `/`)."""
        route = self._route()
        reading = self.command in ("GET", "HEAD")
        shell = reading and route == "/"
        # An art image or a site icon (M25-05): no key; each route answers
        # any query with 400 itself.
        # A three.js file (M25-16, ADR-0034): no key either, as a module
        # import cannot send one; its route answers any query with 400.
        art = reading and (
            _ART_ROUTE.fullmatch(route) is not None
            or _SITE_ICON_ROUTE.fullmatch(route) is not None
            or route in _vendor()
        )
        refusal = self._check(shell, icon=reading and route == _ICON, art=art)
        if refusal is not None:
            query = self.path.partition("?")[2].partition("#")[0]
            if shell and refusal == "token" and query.startswith("boot="):
                # A wrong link, or one of an earlier `wowlab ui`: a
                # sentence, not JSON.
                self._reply(403, _NO_SESSION.encode("utf-8"), "text/plain; charset=utf-8")
            else:
                self._error(403, refusal)
            return None
        return route

    # ── methods ──

    def do_GET(self) -> None:
        path = self._checked()
        if path is None:
            return
        files = static_files()
        if path == "/" and self._booted:
            self._reply(200, self.server.booted_shell(), "text/html; charset=utf-8")
        elif path in files:
            self._reply(200, files[path], "text/html; charset=utf-8")
        elif path == _ICON:
            self._reply(200, _icon(), "image/svg+xml")
        elif path == "/api/commands":
            self._reply(200, self.server.commands_body, "application/json")
        elif path == _LOOKS_PAGE:
            self._looks_page()
        elif path == _LIVE:
            self._live()
        elif path in (_CHAR_MODEL, _CHAR_MODEL_FACTS):
            self._char_model(path)
        elif _ART_ROUTE.fullmatch(path):
            self._art(path)
        elif _SITE_ICON_ROUTE.fullmatch(path):
            self._site_icon(path)
        elif path in _vendor():
            self._vendor_file(path)
        elif path in ("/api/run", _ART_ADD):
            self._error(405, "method_not_allowed")
        else:
            self._error(404, "not_found")

    def _looks_page(self) -> None:
        """`GET /api/looks-page`: nothing but the token, if anything, in the
        query, so no request can name a file; the path is the server's own."""
        query = self.path.partition("?")[2].partition("#")[0]
        names = {name for name, _ in urllib.parse.parse_qsl(query, keep_blank_values=True)}
        if not names <= {"token"}:
            self._error(400, "bad_request")
            return
        try:
            body = _looks_page_body(self.server.output_cap_bytes)
        except _RefusedError as refused:
            self._error(refused.status, refused.code)
            return
        self._reply(200, body, "application/json; charset=utf-8")

    def _live(self) -> None:
        """`GET /api/live`: the token and at most one `flavor`, a flavor
        folder's name, in the query, and nothing else."""
        query = self.path.partition("?")[2].partition("#")[0]
        try:
            pairs = urllib.parse.parse_qsl(query, keep_blank_values=True, max_num_fields=4)
        except ValueError:
            self._error(400, "bad_request")
            return
        names = [name for name, _ in pairs]
        flavors = [value for name, value in pairs if name == "flavor"]
        if not set(names) <= {"token", "flavor"} or len(flavors) > 1:
            self._error(400, "bad_request")
            return
        try:
            body = self.server.live_body(flavors[0] if flavors and flavors[0] else None)
        except _RefusedError as refused:
            self._error(refused.status, refused.code)
            return
        except OSError:
            self._error(500, "watch_failed")
            return
        self._reply(200, body, "application/json; charset=utf-8")

    def _char_model(self, path: str) -> None:
        """`GET /api/char-model` and `/api/char-model-facts`: the token,
        `account`, `realm` and `character` (folder names, each once and not
        empty) and at most one `flavor` in the query, and nothing else; the
        `.glb` the server finds for them (`_char_model_file`), copied to the
        socket a MiB at a time and never held whole, or its facts file
        (`_char_model_facts`); else 404 `not_found`, which names no path.
        HEAD reads only the model's header."""
        query = self.path.partition("?")[2]
        if "#" in query:
            self._error(400, "bad_request")
            return
        try:
            pairs = urllib.parse.parse_qsl(query, keep_blank_values=True, max_num_fields=6)
        except ValueError:
            self._error(400, "bad_request")
            return
        names = [name for name, _ in pairs]
        given = dict(pairs)
        if (
            not set(names) <= _CHAR_MODEL_FIELDS
            or len(names) != len(set(names))
            or not all(given.get(name) for name in _CHAR_MODEL_NAMES)
        ):
            self._error(400, "bad_request")
            return
        who = (given["account"], given["realm"], given["character"], given.get("flavor") or None)
        try:
            if path == _CHAR_MODEL_FACTS:
                facts = _char_model_facts(*who)
            else:
                handle, size = _char_model_file(*who)
        except _RefusedError as refused:
            self._error(refused.status, refused.code)
            return
        if path == _CHAR_MODEL_FACTS:
            self._reply(200, facts, "application/json")
            return
        with handle:
            self.close_connection = True
            self.send_response(200)
            self.send_header("Content-Type", "model/gltf-binary")
            self.send_header("Content-Length", str(size))
            self.send_header("Connection", "close")
            self.end_headers()
            if self.command == "HEAD":
                return
            left = size
            try:
                while left > 0:
                    chunk = handle.read(min(_COPY_CHUNK, left))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    left -= len(chunk)
            except OSError:
                return

    def _art(self, path: str) -> None:
        """`GET /api/art/<sha256>.<ext>`: the path and nothing else (no
        query, no fragment), one image read through `ArtStore.read_image`,
        typed by its recorded kind. Every store refusal is a 404 that names
        no path."""
        if self.path != path:
            self._error(400, "bad_request")
            return
        from wowlab_core.artstore import ArtStore, ArtStoreError

        name = path.removeprefix(_ART_PREFIX)
        try:
            found = ArtStore().read_image(name.partition(".")[0])
        except (ArtStoreError, OSError, ValueError):
            found = None
        if found is None or found[0].file_name != name:
            self._error(404, "not_found")
            return
        entry, data = found
        self._reply(200, data, _ART_TYPES[entry.kind])

    def _site_icon(self, path: str) -> None:
        """`GET /site-icon/<site>.<ext>`: the path and nothing else (no
        query, no fragment), one shipped icon with its fixed type."""
        if self.path != path:
            self._error(400, "bad_request")
            return
        found = _site_icon(path)
        if found is None:
            self._error(404, "not_found")
            return
        self._reply(200, found[0], found[1])

    def _vendor_file(self, path: str) -> None:
        """`GET /vendor/three/<file>`: the path and nothing else (no query,
        no fragment), one of the six files of `_VENDOR_FILES`, as JavaScript
        (a module script must be served with a JavaScript type)."""
        if self.path != path:
            self._error(400, "bad_request")
            return
        self._reply(200, _vendor()[path], "text/javascript; charset=utf-8")

    def do_HEAD(self) -> None:
        self.do_GET()

    def do_OPTIONS(self) -> None:
        if self._checked() is not None:
            self._error(405, "method_not_allowed")

    def do_POST(self) -> None:
        path = self._checked()
        if path is None:
            return
        if path == _ART_ADD:
            self._art_add()
            return
        if path != "/api/run":
            if (
                path in static_files()
                or path in (_LOOKS_PAGE, _ICON, _LIVE, _CHAR_MODEL, _CHAR_MODEL_FACTS)
                or _ART_ROUTE.fullmatch(path)
                or _SITE_ICON_ROUTE.fullmatch(path)
                or path in _vendor()
            ):
                self._error(405, "method_not_allowed")
            else:
                self._error(404, "not_found")
            return
        body = self._body()
        if body is None:
            return
        try:
            request = json.loads(body)
        except (ValueError, UnicodeDecodeError):
            self._error(400, "bad_request")
            return
        try:
            run = self._run(request)
        except _RefusedError as refused:
            self._error(refused.status, refused.code)
            return
        except OSError:
            self._error(500, "run_failed")
            return
        self._run_reply(run)

    def _art_add(self) -> None:
        """`POST /api/art/add` (ADR-0046 (2), M25-04), after the Host,
        Origin and session checks: the body, at most `MAX_ART_ADD_BYTES`,
        is the picture; the query names the slot and who it is for
        (`_art_add_params`). The body is read before the query is judged,
        so a refusal is not lost to a reset while the picture still
        arrives. Answers as `/api/run` does."""
        body = self._body(MAX_ART_ADD_BYTES)
        if body is None:
            return
        query = self.path.partition("?")[2]
        try:
            if "#" in query:
                raise _RefusedError(400, "bad_request")
            run = self.server.run_art_add(_art_add_params(query), body)
        except _RefusedError as refused:
            self._error(refused.status, refused.code)
            return
        except OSError:
            self._error(500, "run_failed")
            return
        self._run_reply(run)

    def _run_reply(self, run: _Run) -> None:
        pieces = run.response()
        self.close_connection = True
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(sum(len(piece) for piece in pieces)))
        self.send_header("Connection", "close")
        self.end_headers()
        for piece in pieces:
            self.wfile.write(piece)

    def _body(self, limit: int = MAX_BODY_BYTES) -> bytes | None:
        """The POST body, read only once it is known to be at most `limit`."""
        if self.headers.get_all("Transfer-Encoding"):
            self._error(400, "bad_request")
            return None
        lengths = self.headers.get_all("Content-Length") or []
        if len(lengths) != 1 or not _DIGITS.fullmatch(lengths[0].strip()):
            self._error(411 if not lengths else 400, "bad_request")
            return None
        digits = lengths[0].strip()
        if len(digits) > 12 or int(digits) > limit:
            self._error(413, "too_large")
            return None
        length = int(digits)
        body = self.rfile.read(length)
        if len(body) != length:
            self._error(400, "bad_request")
            return None
        return body

    def _run(self, request: object) -> _Run:
        if not isinstance(request, dict):
            raise _RefusedError(400, "bad_request")
        command = request.get("command")
        params = request.get("params", {})
        if not isinstance(command, list) or not all(isinstance(p, str) for p in command):
            raise _RefusedError(400, "bad_request")
        if not isinstance(params, dict):
            raise _RefusedError(400, "bad_request")
        token = request.get("confirm")
        if "confirm" in request and (
            not isinstance(token, str) or not 0 < len(token) <= _MAX_CONFIRM_TOKEN
        ):
            raise _RefusedError(400, "bad_request")
        leaf = self.server.leaves.get(tuple(command))
        if leaf is None:
            if token is not None:
                self.server._spend(token)  # presented, so spent
            raise _RefusedError(403, "not_a_command")
        return self.server.run_leaf(leaf, params, token)


# ─── the entry point ─────────────────────────────────────────────────────────


def _default_wowlab_argv() -> list[str]:
    """The running interpreter by absolute path, never a name on PATH, with
    the working directory kept off the import path (`-P`)."""
    if not sys.executable or not Path(sys.executable).is_absolute():
        raise RuntimeError("the running interpreter has no absolute path to start runs with")
    return [sys.executable, "-P", "-m", "wowlab_core"]


def make_server(
    *,
    command: Any = None,
    wowlab_argv: Sequence[str] | None = None,
    timeout_s: float = DEFAULT_TIMEOUT_S,
    output_cap_bytes: int = DEFAULT_OUTPUT_CAP_BYTES,
) -> UiServer:
    """The `wowlab ui` server on `127.0.0.1` at a free port, bound and not
    yet serving: the caller runs `serve_forever()`, then `shutdown()` and
    `server_close()`.

    `command` is the root Click command whose leaves may run (`None`: the
    CLI's own). `wowlab_argv` starts "the same `wowlab`" (`None`: this
    interpreter, `-P -m wowlab_core`). `timeout_s` and `output_cap_bytes`
    bound every run and cannot be turned off."""
    seconds = _positive_seconds(timeout_s)
    cap = _positive_bytes(output_cap_bytes)
    if command is None:
        import typer

        from wowlab_core import cli

        command = typer.main.get_command(cli.app)
    if wowlab_argv is None:
        wowlab_argv = _default_wowlab_argv()
    if isinstance(wowlab_argv, str) or not wowlab_argv:
        raise TypeError("wowlab_argv must be a non-empty sequence of strings")
    return UiServer(_read_tree(command), [str(a) for a in wowlab_argv], seconds, cap)
