"""The art route (M23-09, ADR-0041 (4)): `GET /api/art/<sha256>.<ext>`.

An `<img>` cannot send the session header, so this one route needs no key,
as the tab icon needs none; it keeps the Host and Origin checks, and every
response's `Cross-Origin-Resource-Policy: same-origin`. It takes no query,
makes no network call, reads through `ArtStore.read_image` only, and types
the image by the kind the index recorded. Every store refusal is a 404 that
names no path.

Every case runs a server on the planted Click tree with the user data
directory redirected into `tmp_path`, so the art store is a stand-in. The
images are `constructed` (a kind's leading bytes and filler, labelled as
such: L8's allowance for wowlab's own files; the sniffer that reads real
images is graded in `test_imagesniff*.py`). Nothing reads or writes an
install.
"""

from __future__ import annotations

import hashlib
import os
import socket
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
import test_ui_server as srv
from _user_dirs import redirect_user_dirs

from wowlab_core import artstore, pictures
from wowlab_core.artstore import ArtStore

recorder = srv.recorder

PNG_HEAD = b"\x89PNG\r\n\x1a\n"
JPEG_HEAD = b"\xff\xd8\xff"
WEBP_HEAD = b"RIFF\0\0\0\0WEBPVP8 "


@dataclass(frozen=True)
class Sniff:
    kind: artstore.ImageKind = "png"
    width: int = 64
    height: int = 64


def _image(head: bytes, tag: bytes, size: int = 96) -> bytes:
    """A constructed image: a kind's leading bytes, then filler."""
    body = head + tag
    return body + b"\0" * max(0, size - len(body))


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@dataclass
class Art:
    server: Any
    store: ArtStore
    png: bytes
    jpeg: bytes
    webp: bytes

    def path(self, data: bytes, ext: str) -> str:
        return f"/api/art/{_sha(data)}.{ext}"

    def file(self, data: bytes, ext: str) -> Path:
        return self.store.images_dir / f"{_sha(data)}.{ext}"


@pytest.fixture
def art(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, recorder: srv.Recorder) -> Iterator[Art]:
    redirect_user_dirs(monkeypatch, tmp_path / "home")
    store = ArtStore()
    assert tmp_path in store.root.parents
    png = _image(PNG_HEAD, b"png")
    jpeg = _image(JPEG_HEAD, b"jpeg")
    webp = _image(WEBP_HEAD, b"webp")
    store.put(png, Sniff("png"), source="steamgriddb", author="someone", asset_id="1")
    store.put(jpeg, Sniff("jpeg"), source="steamgriddb")
    store.put(webp, Sniff("webp"), source="steamgriddb")
    with srv._serving(command=srv._planted_tree(), wowlab_argv=recorder.argv) as server:
        yield Art(server, store, png, jpeg, webp)


def _not_found(reply: srv.Reply, art: Art) -> None:
    """A 404 that names no path of the store."""
    assert (reply.status, reply.error()) == (404, "not_found")
    assert reply.json() == {"error": "not_found"}
    assert str(art.store.root).encode() not in reply.body
    assert b"/" not in reply.body and b"\\" not in reply.body


# ─── it answers, typed by the recorded kind ──────────────────────────────────


@pytest.mark.parametrize(
    ("which", "ext", "content_type"),
    [("png", "png", "image/png"), ("jpeg", "jpg", "image/jpeg"), ("webp", "webp", "image/webp")],
)
@pytest.mark.parametrize("method", ["GET", "HEAD"])
def test_an_image_answers_without_the_key_constructed(
    art: Art, recorder: srv.Recorder, which: str, ext: str, content_type: str, method: str
) -> None:
    data = getattr(art, which)
    reply = srv._send(art.server, method, art.path(data, ext))
    assert reply.status == 200
    assert reply.all("Content-Type") == [content_type]
    assert reply.body == (data if method == "GET" else b"")
    assert reply.all("Content-Length") == [str(len(data))]
    assert reply.all("X-Content-Type-Options") == ["nosniff"]
    assert reply.all("Cross-Origin-Resource-Policy") == ["same-origin"]
    assert reply.all("Cache-Control") == ["no-store"]
    assert reply.all("Set-Cookie") == []
    assert [k for k, _ in reply.headers if k.lower().startswith("access-control-")] == []
    assert art.server.token.encode() not in reply.body
    assert recorder.calls() == []


def test_the_type_is_the_recorded_kind_never_the_bytes_constructed(art: Art) -> None:
    # Bytes that open as a PNG, recorded as a JPEG (as a sniffer would never
    # record them; planted in the index here): the reply says JPEG.
    data = _image(PNG_HEAD, b"liar")
    index = art.store.index()
    entry = index.images[0].model_copy(
        update={"sha256": _sha(data), "kind": "jpeg", "bytes": len(data), "order": 99}
    )
    (art.store.root / "index.json").write_text(
        index.model_copy(update={"images": [*index.images, entry]}).model_dump_json(),
        encoding="utf-8",
    )
    art.file(data, "jpg").write_bytes(data)
    reply = srv._send(art.server, "GET", art.path(data, "jpg"))
    assert (reply.status, reply.all("Content-Type")) == (200, ["image/jpeg"])
    assert reply.body == data


@pytest.mark.parametrize(("which", "ext"), [("png", "jpg"), ("png", "webp"), ("jpeg", "png")])
def test_an_extension_that_is_not_the_recorded_kinds_is_not_found_constructed(
    art: Art, which: str, ext: str
) -> None:
    _not_found(srv._send(art.server, "GET", art.path(getattr(art, which), ext)), art)


def test_an_image_the_index_does_not_list_is_not_found_constructed(art: Art) -> None:
    stray = _image(PNG_HEAD, b"stray")
    art.file(stray, "png").write_bytes(stray)
    _not_found(srv._send(art.server, "GET", art.path(stray, "png")), art)
    _not_found(srv._send(art.server, "GET", "/api/art/" + "0" * 64 + ".png"), art)


def test_no_store_at_all_is_not_found_and_makes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, recorder: srv.Recorder
) -> None:
    redirect_user_dirs(monkeypatch, tmp_path / "home")
    store = ArtStore()
    with srv._serving(command=srv._planted_tree(), wowlab_argv=recorder.argv) as server:
        reply = srv._send(server, "GET", "/api/art/" + "a" * 64 + ".png")
    assert (reply.status, reply.error()) == (404, "not_found")
    assert not store.root.exists()


# ─── the store's refusals: 404, no path ──────────────────────────────────────


def test_a_missing_file_is_not_found_constructed(art: Art) -> None:
    art.file(art.png, "png").unlink()
    _not_found(srv._send(art.server, "GET", art.path(art.png, "png")), art)


def test_a_file_gone_during_a_repair_is_not_found_constructed(
    art: Art, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The file is there when it is checked and gone when it is opened, as
    # when a put repairs it between the two.
    real = ArtStore._read_file

    def gone(self: ArtStore, path: Path, limit: int) -> bytes | None:
        if path.parent == self.images_dir:
            return None
        return real(self, path, limit)

    monkeypatch.setattr(ArtStore, "_read_file", gone)
    _not_found(srv._send(art.server, "GET", art.path(art.png, "png")), art)


def test_a_damaged_file_is_not_found_constructed(art: Art) -> None:
    path = art.file(art.png, "png")
    path.chmod(0o600)
    path.write_bytes(_image(PNG_HEAD, b"other"))
    _not_found(srv._send(art.server, "GET", art.path(art.png, "png")), art)


def test_a_link_is_not_followed_constructed(art: Art, tmp_path: Path) -> None:
    outside = tmp_path / "outside.png"
    outside.write_bytes(art.png)  # the very bytes the name promises
    path = art.file(art.png, "png")
    path.unlink()
    try:
        path.symlink_to(outside)
    except OSError as exc:  # Windows without the privilege
        pytest.skip(f"cannot make a symlink here: {exc}")
    reply = srv._send(art.server, "GET", art.path(art.png, "png"))
    _not_found(reply, art)
    assert art.png not in reply.body


def test_a_file_with_another_hard_link_is_not_found_constructed(art: Art, tmp_path: Path) -> None:
    outside = tmp_path / "outside.png"
    try:
        os.link(art.file(art.png, "png"), outside)
    except OSError as exc:
        pytest.skip(f"cannot make a hard link here: {exc}")
    _not_found(srv._send(art.server, "GET", art.path(art.png, "png")), art)


def test_a_folder_is_not_found_constructed(art: Art) -> None:
    path = art.file(art.png, "png")
    path.unlink()
    path.mkdir()
    _not_found(srv._send(art.server, "GET", art.path(art.png, "png")), art)


def test_a_linked_images_folder_is_not_found_constructed(art: Art, tmp_path: Path) -> None:
    elsewhere = tmp_path / "elsewhere"
    art.store.images_dir.rename(elsewhere)
    try:
        art.store.images_dir.symlink_to(elsewhere, target_is_directory=True)
    except OSError as exc:
        pytest.skip(f"cannot make a symlink here: {exc}")
    _not_found(srv._send(art.server, "GET", art.path(art.png, "png")), art)


def test_an_unreadable_index_is_not_found_constructed(art: Art) -> None:
    (art.store.root / "index.json").write_text("{not json", encoding="utf-8")
    _not_found(srv._send(art.server, "GET", art.path(art.png, "png")), art)


# ─── the request is the path and nothing else ────────────────────────────────


@pytest.mark.parametrize(
    "suffix", ["?", "?x=1", "?token={token}", "?boot={boot}", "#", "#x", "?#", "#?x"]
)
def test_a_query_or_fragment_is_refused_constructed(art: Art, suffix: str) -> None:
    target = art.path(art.png, "png") + suffix.format(token=art.server.token, boot=art.server.boot)
    reply = srv._send(art.server, "GET", target)
    assert (reply.status, reply.error()) == (400, "bad_request"), target
    assert art.png not in reply.body


def _shapes(sha: str) -> list[str]:
    return [
        "/api/art",
        "/api/art/",
        f"/api/art/{sha}",
        f"/api/art/{sha}.",
        f"/api/art/{sha}.gif",
        f"/api/art/{sha}.svg",
        f"/api/art/{sha}.jpeg",
        f"/api/art/{sha}.PNG",
        f"/api/art/{sha}.png/",
        f"/api/art/{sha}.png.png",
        f"/api/art/{sha.upper()}.png",
        f"/api/art/{sha[:-1]}.png",
        f"/api/art/{sha}0.png",
        f"/api/art/x{sha}.png",
        f"/api/art//{sha}.png",
        f"/api/art/./{sha}.png",
        f"/api/art/../art/{sha}.png",
        f"/api/art/images/{sha}.png",
        f"/api/ART/{sha}.png",
        f"/api/art/%2e%2e/{sha}.png",
        f"/api/art/{sha}%2epng",
        f"/api/art/{sha}.png%00",
        f"/api/art/{sha}.png%3F",
        f"/api/art/{sha}.png;x",
        "/api/art/index.json",
        "/api/art/.lock",
        f"http://127.0.0.1/api/art/{sha}.png",
    ]


def test_another_path_shape_needs_the_key_constructed(art: Art) -> None:
    for target in _shapes(_sha(art.png)):
        reply = srv._send(art.server, "GET", target)
        assert (reply.status, reply.error()) == (403, "token"), target
        assert art.png not in reply.body
        # With the key it is still no image.
        keyed = srv._send(art.server, "GET", srv._target(art.server, target))
        assert keyed.status in (400, 403, 404), target
        assert art.png not in keyed.body, target


def test_a_doubled_leading_slash_is_the_same_route_constructed(art: Art) -> None:
    # `http.server` folds a leading `//` into `/` before any route is read
    # (for every route, not this one), so this is the same image under the
    # same checks, never another file.
    target = "/" + art.path(art.png, "png")
    reply = srv._send(art.server, "GET", target)
    assert (reply.status, reply.body) == (200, art.png)
    reply = srv._send(art.server, "GET", target, origin="http://evil.example")
    assert (reply.status, reply.error()) == (403, "origin")


# ─── Host, Origin and the method still apply ─────────────────────────────────


def test_a_wrong_host_or_origin_is_refused_constructed(art: Art) -> None:
    path = art.path(art.png, "png")
    port = srv._port(art.server)
    for host in srv._bad_hosts(port):
        reply = srv._send(art.server, "GET", path, host=host)
        assert (reply.status, reply.error()) == (403, "host"), host
        assert art.png not in reply.body
    for origin in ("http://evil.example", "null", f"https://127.0.0.1:{port}", ""):
        reply = srv._send(art.server, "GET", path, origin=origin)
        assert (reply.status, reply.error()) == (403, "origin"), origin
        assert art.png not in reply.body
        # The refusal carries the same headers.
        assert reply.all("Cross-Origin-Resource-Policy") == ["same-origin"]
    reply = srv._send(art.server, "GET", path, origin=f"http://127.0.0.1:{port}")
    assert reply.status == 200 and reply.body == art.png
    reply = srv._send(art.server, "GET", path, host=f"localhost:{port}")
    assert reply.status == 200 and reply.body == art.png


def test_only_reading_needs_no_key_constructed(art: Art, recorder: srv.Recorder) -> None:
    path = art.path(art.png, "png")
    for method in ("POST", "PUT", "DELETE", "OPTIONS", "PATCH"):
        reply = srv._send(art.server, method, path, body=b"{}" if method == "POST" else None)
        assert reply.status in (403, 501), method
        assert art.png not in reply.body
    reply = srv._send(art.server, "POST", srv._target(art.server, path), body=b"{}")
    assert (reply.status, reply.error()) == (405, "method_not_allowed")
    assert recorder.calls() == []


# ─── every other route still needs the key ───────────────────────────────────


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/api/commands"),
        ("HEAD", "/api/commands"),
        ("GET", "/api/live"),
        ("GET", "/api/looks-page"),
        ("POST", "/api/run"),
        ("POST", "/"),
        ("GET", "/no-such-page"),
        ("GET", "/favicon.svg?x=1"),
    ],
)
def test_every_other_route_still_needs_the_key(art: Art, method: str, path: str) -> None:
    body = b'{"command": ["echo"], "params": {"path": "x"}}' if method == "POST" else None
    reply = srv._send(art.server, method, path, body=body)
    assert reply.status == 403, path
    if method != "HEAD":
        assert reply.error() == "token", path


def test_every_static_file_but_the_shell_still_needs_the_key(art: Art) -> None:
    for path in srv._ui().static_files():
        if path == "/":
            continue
        reply = srv._send(art.server, "GET", path)
        assert (reply.status, reply.error()) == (403, "token"), path


# ─── the CSP and no-store are unchanged ──────────────────────────────────────


def test_the_csp_and_no_store_are_unchanged_constructed(art: Art) -> None:
    ui = srv._ui()
    image = srv._send(art.server, "GET", art.path(art.png, "png"))
    missing = srv._send(art.server, "GET", "/api/art/" + "0" * 64 + ".png")
    shell = srv._send(art.server, "GET", "/")
    expected = ui._shell()[1]
    for reply in (image, missing, shell):
        assert reply.all("Content-Security-Policy") == [expected]
        assert reply.all("Cache-Control") == ["no-store"]
        assert reply.all("X-Content-Type-Options") == ["nosniff"]
        assert reply.all("Cross-Origin-Resource-Policy") == ["same-origin"]
    directives = dict(d.split(" ", 1) for d in expected.split("; "))
    # `img-src 'self'` covers the route: no `data:`, no new host; `blob:`
    # is the paperdoll model's textures (M25-43, ADR-0034's amendment).
    assert directives["img-src"] == "'self' " + " ".join(pictures.ORIGINS.values()) + " blob:"
    assert directives["default-src"] == "'none'"
    assert directives["connect-src"] == "'self' blob:"
    assert directives["frame-ancestors"] == "'none'"


# ─── no network call ─────────────────────────────────────────────────────────


def test_the_route_makes_no_network_call_constructed(
    art: Art, monkeypatch: pytest.MonkeyPatch
) -> None:
    port = srv._port(art.server)
    looked_up: list[object] = []
    real_getaddrinfo = socket.getaddrinfo
    real_connect = socket.socket.connect

    def getaddrinfo(host: object, *args: Any, **kwargs: Any) -> Any:
        if host != "127.0.0.1":
            looked_up.append(host)
            raise OSError("no network in this test")
        return real_getaddrinfo(host, *args, **kwargs)  # type: ignore[arg-type]

    def connect(self: socket.socket, address: Any) -> None:
        if not (isinstance(address, tuple) and address[:2] == ("127.0.0.1", port)):
            looked_up.append(address)
            raise OSError("no network in this test")
        real_connect(self, address)

    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)
    monkeypatch.setattr(socket.socket, "connect", connect)
    reply = srv._send(art.server, "GET", art.path(art.png, "png"))
    assert reply.status == 200 and reply.body == art.png
    _not_found(srv._send(art.server, "GET", "/api/art/" + "0" * 64 + ".png"), art)
    assert looked_up == []
