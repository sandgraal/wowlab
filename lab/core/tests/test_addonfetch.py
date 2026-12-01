"""The parts every addon source shares (M25-24, ADR-0043 (1), (2), (7)).

The packaged list of sites and hosts, the player's keys (kept in a folder of
their own, 0600, refused when others can read them, in an install or through
a link), and `get_json`: what each request carries, the cap on an answer,
and the redirect rule (only to a host listed for the same source, never with
the key or any `Authorization` header).

No test touches the network (ADR-0012): every socket is refused and
recorded, and the requests that go out are answered by a stand-in for the
https handler's `https_open`, so urllib's real opener and redirect handling
run around it. The answers are GitHub's recorded replies
(`fixtures/github/`) where one is read; the hostile answers (oversize, not
JSON, redirects elsewhere) are constructed, and their test ids say so. The
user's folders are redirected into `tmp_path`.
"""

from __future__ import annotations

import copy
import io
import itertools
import json
import os
import pickle
import socket
import stat
import urllib.request
import urllib.response
from collections.abc import Callable
from email.message import Message
from pathlib import Path
from typing import Any, cast

import pytest
from _user_dirs import redirect_user_dirs

from wowlab_core import addonfetch, httpsget

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "github"
QUESTIE = FIXTURES / "Questie--Questie.2026-12-01.json"
API = "https://api.github.com/repos/Questie/Questie/releases?per_page=10"
TOKEN = "ghp_" + "x" * 36  # constructed: the shape of a classic token, not one


@pytest.fixture(autouse=True)
def no_network(monkeypatch: pytest.MonkeyPatch) -> list[object]:
    tried: list[object] = []

    def refuse(*args: object, **kwargs: object) -> None:
        tried.append(args)
        raise AssertionError("a test tried to open a network connection")

    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket.socket, "connect", refuse)
    return tried


@pytest.fixture(autouse=True)
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder = tmp_path / "home"
    folder.mkdir()
    redirect_user_dirs(monkeypatch, folder)
    return folder


Answer = tuple[int, dict[str, str], bytes]


class Server:
    """Stands in for every https host (constructed): records each request's
    URL and headers, and answers from `routes`."""

    def __init__(self, routes: dict[str, Answer]) -> None:
        self.routes = routes
        self.seen: list[tuple[str, dict[str, str]]] = []

    def https_open(self, req: urllib.request.Request) -> urllib.response.addinfourl:
        sent = {k.lower(): v for k, v in req.header_items()}
        self.seen.append((req.full_url, sent))
        code, extra, body = self.routes.get(req.full_url, (404, {}, b""))
        headers = Message()
        for k, v in extra.items():
            headers[k] = v
        answer = urllib.response.addinfourl(io.BytesIO(body), headers, req.full_url, code)
        cast(Any, answer).msg = "constructed"
        return answer


@pytest.fixture
def serve(monkeypatch: pytest.MonkeyPatch) -> Callable[[dict[str, Answer]], Server]:
    def install(routes: dict[str, Answer]) -> Server:
        server = Server(routes)
        monkeypatch.setattr(
            urllib.request.HTTPSHandler, "https_open", lambda self, req: server.https_open(req)
        )
        return server

    return install


def _github() -> addonfetch.Source:
    return addonfetch.source("github")


# ─── the packaged list ───────────────────────────────────────────────────────


def test_the_packaged_list_names_github_and_its_recorded_hosts() -> None:
    sources = addonfetch.load_sources()
    assert set(sources) == {"github"}
    src = sources["github"]
    assert src.api_hosts == {"api.github.com"}
    assert src.download_hosts == {"github.com", "release-assets.githubusercontent.com"}
    assert src.key == "optional"
    for host in src.hosts:
        assert "2026-12-01" in host.recorded, host.host
    assert "Read 2026-12-01" in src.terms_read and "section H" in src.terms_read


@pytest.mark.parametrize(
    ("text", "why"),
    [
        (
            '[sources.x1]\nname="X"\nkey="optional"\nkey_name="k"\nkey_pattern="a+"\n'
            'key_header="A"\nterms="t"\nterms_read="r"\nhost=[]\n',
            "no api host",
        ),
        (
            '[sources.x1]\nname="X"\nkey="optional"\nkey_name="k"\nkey_pattern="a+"\n'
            'key_header="A"\nterms="t"\nterms_read="r"\n'
            '[[sources.x1.host]]\nhost="api.x"\nrole="api"\nrecorded=" "\n',
            "no provenance row",
        ),
        (
            '[sources.x1]\nname="X"\nkey="optional"\nkey_name="k"\nkey_pattern="a+"\n'
            'key_header="A"\nterms="t"\nterms_read=""\n'
            '[[sources.x1.host]]\nhost="api.x"\nrole="api"\nrecorded="seen"\n',
            "terms were not noted",
        ),
        (
            '[sources.x1]\nname="X"\nkey="optional"\nkey_name="k"\nkey_pattern="a+"\n'
            'key_header="A"\nterms="t"\nterms_read="r"\n'
            '[[sources.x1.host]]\nhost="api.x:8443"\nrole="api"\nrecorded="seen"\n',
            "not a plain host name",
        ),
    ],
    ids=["no-api-host", "no-provenance", "terms-not-read", "host-with-port"],
)
def test_a_data_file_without_its_rows_is_refused_constructed(text: str, why: str) -> None:
    with pytest.raises(ValueError, match=why):
        addonfetch.load_sources(text)


def test_an_unknown_site_is_refused_with_the_ones_asked() -> None:
    with pytest.raises(addonfetch.AddonFetchError, match="it asks: github"):
        addonfetch.source("wago")


# ─── the keys ────────────────────────────────────────────────────────────────


def test_a_key_is_kept_private_read_back_and_removed(home: Path) -> None:
    src = _github()
    assert addonfetch.read_key(src) is None
    path = addonfetch.save_key(addonfetch.SourceKey(src, TOKEN))
    assert path == addonfetch.key_dir() / "github.json"
    assert home in path.parents
    if os.name == "posix":
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
        assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    assert [p.name for p in path.parent.iterdir()] == ["github.json"]
    kept = addonfetch.read_key(src)
    assert kept is not None and kept.value() == TOKEN
    assert addonfetch.has_key(src)
    assert addonfetch.remove_key(src) is True
    assert addonfetch.remove_key(src) is False
    assert addonfetch.read_key(src) is None


def test_the_key_hides_its_value_and_cannot_be_copied() -> None:
    key = addonfetch.SourceKey(_github(), TOKEN)
    assert TOKEN not in repr(key) and TOKEN not in str(key) and TOKEN not in f"{key}"
    for attempt in (lambda: pickle.dumps(key), lambda: copy.copy(key), lambda: copy.deepcopy(key)):
        with pytest.raises(TypeError):
            attempt()


@pytest.mark.parametrize(
    "value", ["", "short", "ghp_has space" + "x" * 20, "ghp_" + "x" * 30 + "\n", "a$b" * 10]
)
def test_a_key_that_is_not_one_is_refused_and_not_quoted_constructed(value: str) -> None:
    with pytest.raises(addonfetch.AddonKeyError) as caught:
        addonfetch.SourceKey(_github(), value)
    assert value.strip() == "" or value not in str(caught.value)


def test_the_key_header_is_bound_to_the_api_host_only() -> None:
    src = _github()
    key = addonfetch.SourceKey(src, TOKEN)
    header = key.header(src, "api.github.com")
    assert header.host == "api.github.com" and header.name == "Authorization"
    assert header.value == f"Bearer {TOKEN}"
    with pytest.raises(addonfetch.AddonKeyError):
        key.header(src, "github.com")


@pytest.mark.skipif(os.name != "posix", reason="modes are checked on POSIX only")
def test_a_key_others_can_read_is_refused_and_not_quoted_constructed() -> None:
    src = _github()
    path = addonfetch.save_key(addonfetch.SourceKey(src, TOKEN))
    path.chmod(0o644)
    with pytest.raises(addonfetch.AddonKeyExposedError) as caught:
        addonfetch.read_key(src)
    assert TOKEN not in str(caught.value)
    assert "wowlab addons key set github" in str(caught.value)


def test_a_damaged_key_file_is_refused_and_not_quoted_constructed() -> None:
    src = _github()
    path = addonfetch.save_key(addonfetch.SourceKey(src, TOKEN))
    path.write_text('{"key": "not a token at all"}', encoding="utf-8")
    if os.name == "posix":
        path.chmod(0o600)
    with pytest.raises(addonfetch.AddonKeyError) as caught:
        addonfetch.read_key(src)
    assert "not a token" not in str(caught.value)


@pytest.mark.skipif(os.name != "posix", reason="a link needs POSIX here")
def test_a_key_folder_that_is_a_link_is_refused_constructed(tmp_path: Path) -> None:
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    folder = addonfetch.key_dir()
    folder.parent.mkdir(parents=True, exist_ok=True)
    folder.symlink_to(elsewhere, target_is_directory=True)
    with pytest.raises(addonfetch.AddonKeyError, match="is a link"):
        addonfetch.save_key(addonfetch.SourceKey(_github(), TOKEN))
    assert list(elsewhere.iterdir()) == []


def test_a_key_folder_inside_an_install_is_refused_constructed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    game = tmp_path / "World of Warcraft"
    game.mkdir()
    (game / ".build.info").write_text("constructed\n", encoding="utf-8")
    monkeypatch.setattr(addonfetch, "key_dir", lambda: game / "wowlab" / "addon-keys")
    with pytest.raises(addonfetch.AddonKeyError, match="inside a game install"):
        addonfetch.save_key(addonfetch.SourceKey(_github(), TOKEN))
    assert not (game / "wowlab").exists()


# ─── get_json ────────────────────────────────────────────────────────────────


def test_a_request_names_wowlab_and_carries_the_key_to_the_api_host(
    serve: Callable[[dict[str, Answer]], Server],
) -> None:
    src = _github()
    server = serve({API: (200, {}, QUESTIE.read_bytes())})
    reply = addonfetch.get_json(src, API, addonfetch.SourceKey(src, TOKEN))
    assert reply.status == 200 and isinstance(reply.data, list) and len(reply.data) == 10
    [(url, sent)] = server.seen
    assert url == API
    assert sent["user-agent"] == addonfetch.USER_AGENT
    assert sent["authorization"] == f"Bearer {TOKEN}"


def test_without_a_key_no_authorization_is_sent(
    serve: Callable[[dict[str, Answer]], Server],
) -> None:
    server = serve({API: (200, {}, QUESTIE.read_bytes())})
    addonfetch.get_json(_github(), API)
    [(_, sent)] = server.seen
    assert "authorization" not in sent


def test_an_address_off_the_api_hosts_is_refused_before_sending(
    serve: Callable[[dict[str, Answer]], Server], no_network: list[object]
) -> None:
    server = serve({})
    for url in (
        "https://github.com/Questie/Questie/releases",
        "http://api.github.com/repos/a/b/releases",
        "https://api.github.com:8443/repos/a/b/releases",
        "https://user@api.github.com/repos/a/b/releases",
        "https://api.github.com.example.org/repos/a/b/releases",
    ):
        with pytest.raises(httpsget.HttpsRefusedError):
            addonfetch.get_json(_github(), url)
    assert server.seen == [] and no_network == []


def test_an_oversize_answer_is_refused_not_cut_constructed(
    serve: Callable[[dict[str, Answer]], Server],
) -> None:
    body = b"[" + b" " * addonfetch.MAX_JSON_BYTES + b"]"
    serve({API: (200, {}, body)})
    with pytest.raises(addonfetch.AddonFetchError, match="larger than wowlab reads"):
        addonfetch.get_json(_github(), API)


def test_an_answer_that_is_not_json_is_refused_constructed(
    serve: Callable[[dict[str, Answer]], Server],
) -> None:
    serve({API: (200, {}, b"<html>not json</html>")})
    with pytest.raises(addonfetch.AddonFetchError, match="not JSON"):
        addonfetch.get_json(_github(), API)


def test_a_deeply_nested_answer_is_refused_not_a_traceback_constructed(
    serve: Callable[[dict[str, Answer]], Server],
) -> None:
    depth = 200_000  # within the size cap, deeper than the decoder recurses
    assert 2 * depth < addonfetch.MAX_JSON_BYTES
    serve({API: (200, {}, b"[" * depth + b"]" * depth)})
    with pytest.raises(addonfetch.AddonFetchError, match="not JSON"):
        addonfetch.get_json(_github(), API)


def test_an_error_status_is_a_reply_with_no_data(
    serve: Callable[[dict[str, Answer]], Server],
) -> None:
    serve({API: (403, {}, b'{"message": "rate limit"}')})
    reply = addonfetch.get_json(_github(), API)
    assert reply.status == 403 and reply.data is None


@pytest.mark.parametrize(
    "location",
    [
        "https://evil.example.org/releases",
        "https://github.com/Questie/Questie/releases",  # a download host, not an api host
        "http://api.github.com/repos/Questie/Questie/releases",
        "https://api.github.com:444/repos/Questie/Questie/releases",
        "https://me:pw@api.github.com/repos/Questie/Questie/releases",
    ],
    ids=["other-site", "download-host", "plain-http", "port", "userinfo"],
)
def test_a_redirect_to_an_unlisted_host_is_refused_and_nothing_fetched_constructed(
    serve: Callable[[dict[str, Answer]], Server], location: str
) -> None:
    src = _github()
    server = serve({API: (302, {"Location": location}, b"")})
    with pytest.raises(httpsget.HttpsRefusedError, match="does not follow"):
        addonfetch.get_json(src, API, addonfetch.SourceKey(src, TOKEN))
    assert [url for url, _ in server.seen] == [API]


def test_a_redirect_to_a_listed_host_is_followed_without_the_key_constructed(
    serve: Callable[[dict[str, Answer]], Server],
) -> None:
    """A renamed repository: GitHub answers 301 to the same API under its
    numeric id. Followed, and the token does not go with it."""
    src = _github()
    moved = "https://api.github.com/repositories/31859273/releases?per_page=10"
    server = serve({API: (301, {"Location": moved}, b""), moved: (200, {}, QUESTIE.read_bytes())})
    reply = addonfetch.get_json(src, API, addonfetch.SourceKey(src, TOKEN))
    assert reply.status == 200
    [(first, sent_first), (second, sent_second)] = server.seen
    assert (first, second) == (API, moved)
    assert sent_first["authorization"] == f"Bearer {TOKEN}"
    assert "authorization" not in sent_second
    assert sent_second["user-agent"] == addonfetch.USER_AGENT


def test_a_plain_authorization_header_is_dropped_on_a_redirect_constructed(
    serve: Callable[[dict[str, Answer]], Server],
) -> None:
    moved = "https://api.github.com/repositories/1/releases"
    server = serve({API: (302, {"Location": moved}, b""), moved: (200, {}, b"[]")})
    addonfetch.get_json(_github(), API, headers={"Authorization": "Bearer constructed"})
    assert server.seen[0][1]["authorization"] == "Bearer constructed"
    assert "authorization" not in server.seen[1][1]


def test_a_redirect_chain_or_loop_is_refused_constructed(
    serve: Callable[[dict[str, Answer]], Server],
) -> None:
    hops = [f"https://api.github.com/repositories/{n}/releases" for n in range(6)]
    routes: dict[str, Answer] = {API: (302, {"Location": hops[0]}, b"")}
    for here, there in itertools.pairwise(hops):
        routes[here] = (302, {"Location": there}, b"")
    server = serve(routes)
    with pytest.raises(httpsget.HttpsRefusedError):
        addonfetch.get_json(_github(), API)
    assert len(server.seen) <= httpsget.MAX_LISTED_REDIRECTS + 1
    loop = serve({API: (302, {"Location": API}, b"")})
    with pytest.raises(httpsget.HttpsRefusedError):
        addonfetch.get_json(_github(), API)
    assert len(loop.seen) <= 2


def test_the_recorded_reply_is_what_the_reader_was_graded_on() -> None:
    data = json.loads(QUESTIE.read_bytes())
    assert all(r["author"] is None for r in data)
    assert all(a["uploader"] is None for r in data for a in r["assets"])
