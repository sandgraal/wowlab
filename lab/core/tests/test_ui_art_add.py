"""The upload route (M25-04, ADR-0046 (2)): `POST /api/art/add`.

The page's "Use my image" sends the picture's bytes as the body; the
server checks Host, Origin and the session key before it reads a byte of
it, takes at most 6 MiB, checks the query's slot and character fields, and
runs `wowlab art add - --slot … [--character …]` as any leaf runs, with the
body as the run's standard input. The command sniffs, stores and pins; the
server writes nothing. `art add` itself is refused on `/api/run`, where its
FILE could name a file on this machine.

Two kinds of case. Through the real CLI (`ui.make_server()`'s own `wowlab`,
the owner's schema-4 capture `macos-70450/` copied into `tmp_path`, the home
folder and so the user data directory redirected there): each accepted
picture is a project original under `fixtures/images/` (provenance rows in
the fixtures index), each refused one `constructed` (hostile input, L8).
Through a constructed stand-in `wowlab` that records its argv and a hash of
its standard input: the exact argv, the body passed whole, and every
refusal that runs nothing. Nothing reads or writes a real install.
"""

from __future__ import annotations

import hashlib
import json
import sys
import urllib.parse
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import test_ui_server as srv
from test_cli_art_add import CONSTRUCTED_APNG, CONSTRUCTED_SVG, REAL, _constructed_animated_webp
from test_ui_character import ACCOUNT
from test_ui_character_header import MAGE, install70450
from test_ui_explorer import FLAVOR, home

from wowlab_core import art, ui
from wowlab_core.artstore import ArtStore

__all__ = ["home", "install70450"]  # fixtures, shared

ROUTE = "/api/art/add"
SESSION = "X-Wowlab-Session"

_STAND_IN = """\
import hashlib, json, sys
data = sys.stdin.buffer.read()
with open({calls!r}, "a", encoding="utf-8") as f:
    f.write(json.dumps({{"argv": sys.argv[1:], "sha256": hashlib.sha256(data).hexdigest(),
                        "length": len(data)}}) + "\\n")
sys.stdout.write(json.dumps({{"argv": sys.argv[1:]}}))
"""


class StandIn:
    def __init__(self, tmp_path: Path) -> None:
        self.calls_file = tmp_path / "art_add_calls.jsonl"
        script = tmp_path / "fake_wowlab_art_add_constructed.py"
        script.write_text(_STAND_IN.format(calls=str(self.calls_file)), encoding="utf-8")
        self.argv = [sys.executable, str(script)]

    def calls(self) -> list[dict[str, Any]]:
        if not self.calls_file.exists():
            return []
        text = self.calls_file.read_text(encoding="utf-8")
        return [json.loads(line) for line in text.splitlines() if line]


@pytest.fixture
def stand_in(tmp_path: Path) -> StandIn:
    return StandIn(tmp_path)


@pytest.fixture
def standing(stand_in: StandIn) -> Iterator[Any]:
    """A server on the real Click tree whose runs are the stand-in's."""
    with srv._serving(command=None, wowlab_argv=stand_in.argv) as server:
        yield server


@pytest.fixture
def live_server(install70450: Path) -> Iterator[Any]:
    """A server whose runs are the real `wowlab`, on the copied capture."""
    with srv._serving() as server:
        yield server


def _query(**fields: str) -> str:
    return ROUTE + ("?" + urllib.parse.urlencode(fields) if fields else "")


def _who(slot: str = "hero") -> dict[str, str]:
    return {"slot": slot, "character": MAGE, "account": ACCOUNT, "flavor": FLAVOR}


def _post(
    server: Any,
    body: bytes,
    target: str | None = None,
    *,
    key: str | None = "",
    origin: str | None = None,
    host: object = srv._DEFAULT,
) -> srv.Reply:
    headers = [] if key is None else [(SESSION, key or server.token)]
    return srv._send(
        server,
        "POST",
        target if target is not None else _query(**_who()),
        body=body,
        headers=headers,
        origin=origin,
        host=host,
    )


def _result(reply: srv.Reply) -> dict[str, Any]:
    assert reply.status == 200, reply.body[:300]
    result: dict[str, Any] = reply.json()
    return result


# ─── through the real command ────────────────────────────────────────────────


@pytest.mark.parametrize("kind", ["png", "jpeg", "webp", "webp-vp8l"])
def test_each_accepted_kind_is_stored_and_pinned(live_server: Any, kind: str) -> None:
    data = REAL[kind].read_bytes()
    result = _result(_post(live_server, data))
    assert result["exit_code"] == 0, result["stderr"]
    report = json.loads(result["stdout"])
    entry = report["image"]["entry"]
    assert entry["sha256"] == hashlib.sha256(data).hexdigest()
    assert entry["source"] == "player"
    assert report["scope"] == art.character_scope(MAGE)
    assert [(p["slot"], p["sha256"]) for p in report["pins"]] == [("hero", entry["sha256"])]
    found = ArtStore().read_image(entry["sha256"])
    assert found is not None and found[1] == data
    # The art route serves it back, typed by its recorded kind.
    served = srv._send(live_server, "GET", report["image"]["url"])
    assert served.status == 200 and served.body == data


@pytest.mark.parametrize(
    ("data", "words"),
    [
        pytest.param(CONSTRUCTED_SVG, "SVG picture is not taken", id="constructed-svg"),
        pytest.param(CONSTRUCTED_APNG, "animated PNG is not taken", id="constructed-apng"),
        pytest.param(
            _constructed_animated_webp(), "animated WebP is not taken", id="constructed-anim-webp"
        ),
        pytest.param(b"", "the picture is empty", id="constructed-empty"),
    ],
)
def test_a_refused_picture_is_the_commands_refusal_and_stores_nothing(
    live_server: Any, data: bytes, words: str
) -> None:
    result = _result(_post(live_server, data))
    assert result["exit_code"] == 1
    assert words in result["stderr"]
    assert ArtStore().index().images == []


def test_an_unknown_character_stores_nothing(live_server: Any) -> None:
    fields = {**_who(), "character": "Nobody"}
    result = _result(_post(live_server, REAL["png"].read_bytes(), _query(**fields)))
    assert result["exit_code"] != 0
    assert ArtStore().index().images == []


# ─── what the server runs ────────────────────────────────────────────────────


def test_the_argv_is_built_as_any_leafs_and_the_body_is_the_standard_input(
    standing: Any, stand_in: StandIn
) -> None:
    data = REAL["png"].read_bytes()
    result = _result(_post(standing, data))
    assert result["exit_code"] == 0
    (call,) = stand_in.calls()
    assert call["argv"] == [
        "art",
        "add",
        "--slot=hero",
        f"--character={MAGE}",
        f"--account={ACCOUNT}",
        f"--flavor={FLAVOR}",
        "--json",
        "--",
        "-",
    ]
    assert (call["sha256"], call["length"]) == (hashlib.sha256(data).hexdigest(), len(data))
    assert standing.token not in json.dumps(call)


def test_the_slot_alone_is_enough(standing: Any, stand_in: StandIn) -> None:
    _result(_post(standing, b"x", _query(slot="crest")))
    (call,) = stand_in.calls()
    assert call["argv"] == ["art", "add", "--slot=crest", "--json", "--", "-"]


def test_six_mib_exactly_is_passed_whole(standing: Any, stand_in: StandIn) -> None:
    data = b"\x89PNG\r\n\x1a\n" + b"\x01" * (ui.MAX_ART_ADD_BYTES - 8)
    _result(_post(standing, data))
    (call,) = stand_in.calls()
    assert call["length"] == ui.MAX_ART_ADD_BYTES
    assert call["sha256"] == hashlib.sha256(data).hexdigest()


def test_constructed_body_past_six_mib_is_refused_unread(standing: Any, stand_in: StandIn) -> None:
    reply = srv._post_headers_only(standing, _query(**_who()) + "&token=" + standing.token, 0)
    assert reply.status == 200  # an empty body reaches the command
    stand_in.calls_file.unlink()
    over = srv._post_headers_only(
        standing, _query(**_who()) + "&token=" + standing.token, ui.MAX_ART_ADD_BYTES + 1
    )
    assert (over.status, over.error()) == (413, "too_large")
    assert stand_in.calls() == []


# ─── refusals that run nothing ───────────────────────────────────────────────


@pytest.mark.parametrize(
    ("key", "origin", "host", "code"),
    [
        pytest.param(None, None, srv._DEFAULT, "token", id="no-key"),
        pytest.param("not-the-key", None, srv._DEFAULT, "token", id="wrong-key"),
        pytest.param("", "http://evil.example", srv._DEFAULT, "origin", id="other-origin"),
        pytest.param("", "null", srv._DEFAULT, "origin", id="null-origin"),
        pytest.param("", None, "evil.example", "host", id="other-host"),
    ],
)
def test_host_origin_and_key_are_checked_first(
    standing: Any, stand_in: StandIn, key: str | None, origin: str | None, host: object, code: str
) -> None:
    reply = _post(standing, REAL["png"].read_bytes(), key=key, origin=origin, host=host)
    assert (reply.status, reply.error()) == (403, code)
    assert stand_in.calls() == []


def test_the_boot_key_opens_nothing_here(standing: Any, stand_in: StandIn) -> None:
    target = _query(**_who()) + "&boot=" + standing.boot
    reply = srv._send(standing, "POST", target, body=b"x")
    assert (reply.status, reply.error()) == (403, "token")
    reply = _post(standing, b"x", key=standing.boot)
    assert (reply.status, reply.error()) == (403, "token")
    assert stand_in.calls() == []


def test_a_refused_request_is_refused_before_its_body_is_read(
    standing: Any, stand_in: StandIn
) -> None:
    reply = srv._post_headers_only(standing, _query(**_who()), 1000)  # no key
    assert (reply.status, reply.error()) == (403, "token")
    reply = srv._post_headers_only(
        standing, _query(**_who()) + "&token=x", 1000, origin="http://evil.example"
    )
    assert (reply.status, reply.error()) == (403, "origin")
    assert stand_in.calls() == []


def test_the_same_origin_is_let_through(standing: Any, stand_in: StandIn) -> None:
    origin = f"http://127.0.0.1:{standing.server_address[1]}"
    assert _result(_post(standing, b"x", origin=origin))["exit_code"] == 0
    assert len(stand_in.calls()) == 1


@pytest.mark.parametrize(
    "target",
    [
        pytest.param(ROUTE, id="no-slot"),
        pytest.param(_query(slot="race_icon"), id="not-a-store-slot"),
        pytest.param(_query(slot="Hero"), id="slot-case"),
        pytest.param(ROUTE + "?slot=hero&slot=crest", id="two-slots"),
        pytest.param(_query(slot="hero", image="/etc/passwd"), id="image-named"),
        pytest.param(_query(slot="hero", root="/tmp"), id="root-named"),
        pytest.param(_query(slot="hero", faction="horde"), id="faction"),
        pytest.param(_query(slot="hero", yes="1"), id="yes"),
        pytest.param(_query(slot="hero", character="--root=/tmp"), id="option-like"),
        pytest.param(_query(slot="hero", character=""), id="empty-character"),
        pytest.param(_query(slot="hero", character="a\x00b"), id="nul"),
        pytest.param(_query(slot="hero", character="a\nb"), id="newline"),
        pytest.param(_query(slot="hero", character="x" * 201), id="too-long"),
        pytest.param(ROUTE + "?slot=hero&&", id="malformed"),
    ],
)
def test_constructed_bad_query_answers_400_and_runs_nothing(
    standing: Any, stand_in: StandIn, target: str
) -> None:
    reply = _post(standing, b"x", target)
    assert (reply.status, reply.error()) == (400, "bad_request")
    assert stand_in.calls() == []


def test_get_is_not_allowed(standing: Any, stand_in: StandIn) -> None:
    reply = srv._send(standing, "GET", _query(slot="hero"), headers=[(SESSION, standing.token)])
    assert (reply.status, reply.error()) == (405, "method_not_allowed")
    assert stand_in.calls() == []


def test_art_add_is_refused_on_the_run_route(standing: Any, stand_in: StandIn) -> None:
    reply = srv._run(standing, ["art", "add"], {"image": "/etc/hosts", "slot": "hero"})
    assert (reply.status, reply.error()) == (403, "excluded")
    reply = srv._run(standing, ["art", "add"], {"image": "-", "slot": "hero"})
    assert (reply.status, reply.error()) == (403, "excluded")
    assert stand_in.calls() == []
    listed = json.loads(srv._send(standing, "GET", srv._target(standing, "/api/commands")).body)
    (leaf,) = [c for c in listed["commands"] if c["path"] == ["art", "add"]]
    assert leaf["excluded"]
