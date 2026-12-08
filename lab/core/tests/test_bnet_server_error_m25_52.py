"""A Blizzard server error on the profile stops a fetch as a refusal does (M25-52).

The Crew tab's "Fetch portraits for this page" runs `blizzard fetch` once
per name and stops on any answer that is not a profile report (a refused
client, a rate limit, an API that cannot be reached). A server error (HTTP
5xx) on the profile itself was a report with the character part in
`error`, so the run went on asking. It now raises `BnetUnavailableError`,
as a server error on the token does: the command prints an error object,
saves nothing, and the run stops there. A server error on a later part
(equipment, portrait, guild) stays that part's `error`
(`test_bnet.py::test_a_part_that_fails_is_said_and_the_rest_fetched_constructed`).

Blizzard's answers are `test_bnet.py`'s constructed replies; every socket
is refused; the install is `test_cli_blizzard.py`'s copy of the
`macos-70888` capture. Nothing reads or writes a real install.
"""

from __future__ import annotations

import json

import pytest
import test_bnet as recorded
import test_cli_blizzard as cli_tests
from test_bnet import CLIENT_ID, SECRET, TOKEN, creds

from wowlab_core import bnet

# Fixtures, shared: every socket refused and the user folders redirected
# (both autouse), the install copied, and the game of its client version.
no_network = recorded.no_network
user_data = recorded.user_data
root = cli_tests.root
game = recorded.game


@pytest.mark.parametrize("status", [500, 502, 503, 504], ids=lambda s: f"constructed: HTTP {s}")
def test_a_server_error_on_the_profile_raises_and_asks_nothing_more_constructed(
    game: bnet.Game, status: int
) -> None:
    send = recorded.Recorded(recorded.answers(profile=recorded.reply(status)))
    with pytest.raises(bnet.BnetUnavailableError, match=f"HTTP {status}") as raised:
        bnet.fetch_profile(creds(), game, "us", recorded.NAME, send=send)
    text = str(raised.value) + repr(raised.value)
    assert SECRET not in text and TOKEN not in text and CLIENT_ID not in text
    assert [r.method for r in send.requests] == ["POST", "GET"]


@pytest.mark.parametrize("status", [403, 418], ids=lambda s: f"constructed: HTTP {s}")
def test_another_profile_answer_is_still_the_parts_error_constructed(
    game: bnet.Game, status: int
) -> None:
    send = recorded.Recorded(recorded.answers(profile=recorded.reply(status)))
    profile, _ = bnet.fetch_profile(creds(), game, "us", recorded.NAME, send=send)
    assert profile.character_state.status == "error"
    assert f"HTTP {status}" in (profile.character_state.detail or "")


def test_the_command_prints_an_error_object_and_saves_nothing_constructed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    send = recorded.Recorded(recorded.answers(profile=recorded.reply(503)))
    monkeypatch.setattr(bnet, "urllib_send", send)
    cli_tests.login()
    done = cli_tests.run("fetch", cli_tests.NAME, "--json")
    assert done.exit_code == 1, done.output
    said = json.loads(done.stdout)
    # Not a profile report (no `configured`): the page's portrait run stops on it.
    assert "configured" not in said
    assert said["kind"] == "BnetUnavailableError" and "HTTP 503" in said["message"]
    assert SECRET not in done.stdout + done.stderr and TOKEN not in done.stdout + done.stderr
    assert not list(bnet.profiles_dir().rglob("*.json"))
