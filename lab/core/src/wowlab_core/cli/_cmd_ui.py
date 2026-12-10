"""`wowlab ui` launch (M16-111)."""

import typer

from wowlab_core.cli._common import (
    _say_err,
    app,
)

# ─── ui ──────────────────────────────────────────────────────────────────────


# How long `wowlab ui` waits for `webbrowser.open` before it starts serving.
_BROWSER_WAIT_S = 1.0


@app.command("ui", short_help="Open the local UI in your browser.")
def ui_command() -> None:
    """Open the local UI in your browser and serve it until Ctrl-C.

    Reading never changes anything. Eighteen commands can change game files;
    each shows a plan and runs only when you confirm, after a snapshot.

    The server listens on 127.0.0.1 only, at a port the system picks, and
    answers only requests that carry its link's random key, or the session
    your browser got from that link. The link, a reload and a second tab
    keep working until you stop wowlab ui; a new wowlab ui makes a new link,
    and the old one stops working.
    The page has five sections. Characters lists every character and shows
    one as the lab-addon last saved it. Backups shows your backups and takes one.
    Addons lists the addons the game may skip, and reads a pasted share
    string (Share strings). Keybinds shows a character's
    key bindings and macros. Its keyboard map and macro panel change them,
    through a plan you confirm; it also lists what the key coach found, each
    with a fix where it has one, and prints a cheat sheet. Advanced holds Explorer (the whole install's files, each
    with whether wowlab may edit it, and what a picked file is and who
    writes it), Gaps (the paths the file map does not describe), Commands
    (this wowlab's commands, run with --json) and Looks (the page that
    `wowlab looks page` writes).

    On the Commands tab, a command that asks first (--yes) runs as a plan
    that changes nothing, and runs for real only when you press Confirm
    under it. snap gc and doctor change only wowlab's own store. The
    commands that change game files are snap restore, undo, profile apply,
    sv merge, macros fix, addon install, addon remove, crew forget, crew
    rate, crew note, crew send, addons disable, addons enable, cvar set,
    sv remove-orphans, addons install, addons update and binds coach, and
    `wowlab undo` reverses each of them. Of these, undo, sv merge, macros
    fix, binds coach, crew forget, crew rate, crew note, crew send, addons
    disable, addons enable, cvar set, sv remove-orphans, addons install and
    addons update refuse when something changed after the plan;
    the others apply what is there when you confirm. ui itself, log tail
    --follow, looks page --out, casc cat --out, char model --out, char
    sim-export --out, char simc --out, char proposal --file, addons install --file, crew scan-log PATH, share show --file, share diff
    --file, share save --file, binds coach --apply, macros fix --apply, snap export, snap rm, blizzard login,
    blizzard logout, art key set, art key remove, addons key set, addons
    key remove, art clear --pins, art add, state import --out, state import
    --replace, state plan --file, mcp allow, mcp deny and wowlab mcp
    itself are not offered, so casc cat and char model write only to their default
    places, char sim-export and char simc write no file, a desired-state file is kept and
    planned only in wowlab's data folder and never written over, a proposal is dropped into the page rather than read from a file, an addon's archive comes from GitHub rather than a file on this computer, crew scan-log reads every combat
    log in the Logs folder it has not read before, a share string is pasted
    rather than read from a file, a proposal file is applied only in a terminal, a Blizzard API client, a SteamGridDB key
    and an addon site's key are added and removed in a terminal, every art
    pin is dropped at once only in a terminal, a picture of your own reaches
    art add only from Choose art's Use my image, which sends the picture
    itself and never a file's path, what wowlab mcp may hand your
    Claude Code is set only in a terminal, and wowlab mcp is started by
    Claude Code.
    If no browser opens, the URL is printed once on stdout."""
    # The browser is opened on a thread: `webbrowser` waits for a browser it
    # runs in the foreground (a text browser, or a `BROWSER` program), and
    # that browser's request must find the server already serving. What it
    # returned is announced as soon as it returns: here if within
    # `_BROWSER_WAIT_S`, else by the thread itself.
    import threading
    import webbrowser

    from wowlab_core import ui

    server = ui.make_server()

    def announce(opened: bool) -> None:
        if opened:
            _say_err(f"wowlab ui: serving on http://127.0.0.1:{server.port}/; Ctrl-C to stop")
        else:
            _say_err("wowlab ui: no browser opened; open this link:")
            typer.echo(server.url)

    lock = threading.Lock()
    outcome: list[bool] = []
    late: list[bool] = []

    def open_browser() -> None:
        try:
            opened = bool(webbrowser.open(server.url))
        except webbrowser.Error:
            opened = False
        with lock:
            outcome.append(opened)
            announce_here = bool(late)
        if announce_here:
            announce(opened)

    try:
        opener = threading.Thread(target=open_browser, name="wowlab-ui-browser", daemon=True)
        opener.start()
        opener.join(_BROWSER_WAIT_S)
        with lock:
            returned = list(outcome)
            if not returned:
                late.append(True)
        if returned:
            announce(returned[0])
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
