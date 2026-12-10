"use strict";
// The page of `wowlab ui` (ADR-0029, §15.6). Five views:
// - the explorer (M13-25, M13-27): the tree of the whole install from
//   `tree --install --explain --json`, and the detail of one path from
//   `explain --json`: its verdict, its snapshot facts, the hints to copy,
//   and a Preview that runs its first view and draws the JSON;
// - the gaps (M13-27): what `filemap gaps --json` reports;
// - the commands the server read from the CLI's Click tree, a field for each
//   declared parameter, and what one run printed. A command the server marks
//   `confirm` (M14-02, M14-03) runs first as its plan; the server alone
//   decides whether the plan may be confirmed, by handing back a one-time
//   token, and Confirm sends that token with the plan's own command and
//   parameters; a confirmed run shows the server's note (its journal record
//   and the `wowlab undo` hint) and never another Confirm. The plan's lines,
//   Confirm's words and how each run ended (its exit code in words) are the
//   server's too (M16-21): the page puts the plan above Confirm, keeps the
//   report behind a closed "Details", and moves focus to the plan's heading,
//   then after Confirm to the sentence that says how it ended;
// - the character (M14-08, M14-09): a picker from `char list --json`, and
//   for the one picked its gear from `char gear --json`, its keys from
//   `char binds --json` and its macros from `char macros --json`;
// - the crew book (M19-06): `crew list --json` and `crew show --json`, and
//   its rate, note and forget through the same confirm step;
// - the looks page (M14-04): `looks page --json`, then the file it wrote,
//   read from /api/looks-page and shown in a sandboxed frame, as its document.
// It holds no game rules and no file-map logic (§14.5 D3): every fact, the
// verdict's level and words included, comes from the CLI's JSON, and this
// script only lays it out. Nothing read from a run is ever parsed as HTML:
// text goes in through textContent only. The home folder is shown as "~".
(function () {
  // The session key (M16-113). The page served for the link `wowlab ui`
  // opened holds it in one <meta> element, which is read and removed here;
  // it is kept in localStorage, which belongs to this origin alone (this
  // server's port included), so a reload and a second tab, which get the
  // page with no key in it, send it too. It is never read from the URL. The
  // link's query leaves the address bar, and so the history, before the
  // first request. Every request sends the key in a header, never a cookie.
  const STORE = "wowlab-session";
  let session = "";
  const given = document.getElementById("wowlab-session");
  if (given) {
    session = given.getAttribute("content") || "";
    given.remove();
  }
  try {
    if (session) window.localStorage.setItem(STORE, session);
    else session = window.localStorage.getItem(STORE) || "";
  } catch (error) {
    // No storage (a locked-down browser): this tab keeps the key it was given.
  }
  if (window.location.search && window.history && typeof window.history.replaceState === "function") {
    window.history.replaceState(null, "", "/");
  }
  const api = (path) => path;
  const keyed = (headers) => Object.assign({ "X-Wowlab-Session": session }, headers || {});
  const NO_SESSION =
    "This page needs the link wowlab ui opened. Open that link again, or, if wowlab ui was stopped, start it again.";
  const byId = (id) => document.getElementById(id);
  // The outside origins the page may link to, by site key (M21-03; ADR-0019's
  // amendments of 2026-10-19 and 2026-11-23): `link_sites.toml`'s sites, sent
  // by the server with the command list, never fetched from outside. Empty
  // until then, so no outside link is drawn before it. The page never
  // requests any of them; a link opens in the player's browser on a click.
  const linkOrigins = new Map();
  let current = null;
  let inputs = [];
  // The plan the server offered Confirm for: its command, the parameters it
  // ran with (sent back as they were, never read from the form again), and
  // its token. Cleared before any other run, and once used.
  let pending = null;
  // Bumped by every pick and run, so a reply that arrives late draws nothing.
  let runSeq = 0;
  let home = "";
  let sep = "/";

  function make(tag, text) {
    const node = document.createElement(tag);
    if (text !== undefined) node.textContent = text;
    return node;
  }

  // A status line holds one short sentence, never a result. A refusal or an
  // error is an alert; anything else is a status (EV-27).
  function announce(node, text, isAlert) {
    node.setAttribute("role", isAlert ? "alert" : "status");
    node.textContent = text;
  }

  function say(text, isAlert) {
    announce(byId("status"), text, Boolean(isAlert));
  }

  // ─── display helpers: layout only ───

  // The home folder written as "~", the way the CLI's text output does.
  function shortHome(text) {
    if (!home || typeof text !== "string") return text;
    if (text === home) return "~";
    let out = text;
    for (const mark of new Set([sep, "/"])) {
      out = out.split(home + mark).join("~" + mark);
    }
    return out;
  }

  // Control, format and separator characters (U+202E reverses the text after
  // it, U+2028 breaks a line) shown as a visible code, never applied.
  const UNSAFE = /[\p{Cc}\p{Cf}\p{Zl}\p{Zp}]/gu;
  function visible(text) {
    if (typeof text !== "string") return "";
    return text.replace(UNSAFE, (ch) => {
      const code = ch.codePointAt(0).toString(16).toUpperCase().padStart(4, "0");
      return "⟨U+" + code + "⟩";
    });
  }

  function shown(text) {
    return visible(shortHome(text));
  }

  // The words of a verdict's badge: Python's label, or the level when an
  // older wowlab sent none.
  function labelOf(verdict) {
    if (verdict && typeof verdict.label === "string" && verdict.label) return verdict.label;
    return verdict && typeof verdict.level === "string" ? verdict.level : "";
  }

  // Text a screen reader reads and the eye does not see.
  function unseen(text) {
    const node = make("span", text);
    node.className = "unseen";
    return node;
  }

  // The verdict as a badge, plus a second marker when `server_label` is set
  // (the server may overwrite the file). The label, the words and the
  // marker's text are Python's; the level only picks a colour. In the tree
  // (`describe`), the words are in the badge for a screen reader and in
  // `title` for a pointer; the detail pane shows them as text.
  function badges(verdict, describe) {
    const out = [];
    if (!verdict) return out;
    const level = typeof verdict.level === "string" ? verdict.level : "";
    const node = make("span", labelOf(verdict));
    node.className = "badge";
    if (/^[a-z_]+$/.test(level)) node.classList.add("badge-" + level);
    // A link keeps its row's level class; `badge-link` overrides its colour.
    if (verdict.link === true) node.classList.add("badge-link");
    // A placeholder (a path under a reparse point that is no link) keeps its
    // level class too; `badge-placeholder` paints it like the label it says.
    if (verdict.placeholder === true) node.classList.add("badge-placeholder");
    if (describe && typeof verdict.words === "string" && verdict.words) {
      node.title = verdict.words;
      node.appendChild(unseen(": " + verdict.words));
    }
    out.push(node);
    if (typeof verdict.server_label === "string" && verdict.server_label) {
      const server = make("span", verdict.server_label);
      server.className = "badge badge-server";
      out.push(server);
    }
    return out;
  }

  // ─── running one command ───

  // One request to /api/run, its whole reply: {result}, or {error} with what
  // to tell the player when the request failed or the server refused it.
  // The shared reader below and the Crew tab's confirm step use it.
  async function postRun(body) {
    let reply;
    let result;
    try {
      reply = await fetch(api("/api/run"), {
        method: "POST",
        cache: "no-store",
        credentials: "omit",
        headers: keyed({ "Content-Type": "application/json" }),
        body: JSON.stringify(body),
      });
      result = await reply.json();
    } catch (error) {
      return { error: "The request failed: " + error };
    }
    if (!reply.ok) return { error: "The server refused this request: " + (result.error || reply.status) };
    return { result: result };
  }

  // Use my image's one request (M25-04): the picture the player chose as the
  // body of /api/art/add, the slot and character in `query`. The reply is a
  // run's, as /api/run's: {result}, or {error}.
  async function postPicture(query, file) {
    let reply;
    let result;
    try {
      reply = await fetch(api("/api/art/add") + "?" + query, {
        method: "POST",
        cache: "no-store",
        credentials: "omit",
        headers: keyed({ "Content-Type": "application/octet-stream" }),
        body: file,
      });
      result = await reply.json();
    } catch (error) {
      return { error: "The request failed: " + error };
    }
    if (!reply.ok) return { error: "The server refused this picture: " + (result.error || reply.status) };
    return { result: result };
  }

  // One run through /api/run: {data} with the parsed --json output, or
  // {error} with what to tell the player. With `partial`, a run that ended
  // with an error and still printed its JSON report gives both (`char list`
  // lists the characters it could read and exits 1 for the others). With
  // `everyFlavor`, the header's flavor is not added: the run reads every
  // flavor folder (the Account tab's `char list --summary`, M17-01).
  async function runJson(command, params, partial, everyFlavor) {
    const posted = await postRun({ command: command, params: everyFlavor ? params || {} : withFlavor(command, params) });
    if (posted.error) return { error: posted.error };
    const result = posted.result;
    if (result.timed_out) return { error: "wowlab " + command.join(" ") + " stopped at its time limit.", timedOut: true };
    if (result.truncated) return { error: "wowlab " + command.join(" ") + " printed more than the page can hold." };
    if (result.exit_code !== 0) {
      const text = String(result.stderr || "").trim();
      const ended = result.outcome && typeof result.outcome.text === "string" ? result.outcome.text : "";
      const error = text || "wowlab " + command.join(" ") + (ended ? ": " + ended : " ended without a message.");
      if (partial) {
        try {
          const data = JSON.parse(result.stdout);
          if (data && typeof data === "object") return { data: data, error: error };
        } catch (_) {
          // no report: the error alone
        }
      }
      return { error: error };
    }
    try {
      // A run that succeeded may still say something on stderr (a caveat).
      return { data: JSON.parse(result.stdout), note: String(result.stderr || "").trim() };
    } catch (_) {
      return { error: "wowlab " + command.join(" ") + " did not print JSON." };
    }
  }

  // ─── the flavor every run uses (M16-114) ───

  // With several flavor folders, the header's picker names the flavor every
  // run passes as --flavor: each command that declares --flavor gets it,
  // unless its own field names one or it reads every flavor folder already
  // (`tree --install`, `doctor --redact` or `--redact-name`). The picker
  // starts on the only flavor that has characters, else on the first whose
  // .build.info row has a version, else on the first, as `char list --json`
  // reports them (on the one it listed, when $WOWLAB_FLAVOR named one), and
  // keeps the choice while the page is open. With one flavor folder it is
  // not shown and no run gets --flavor from it.
  const runFlavor = {
    picked: "", // the flavor folder picked; "" with one flavor folder or before the start
    settle: null,
    ready: null, // settled once the start is known; the Character tab waits for it
    filled: false,
  };
  runFlavor.ready = new Promise((resolve) => {
    runFlavor.settle = resolve;
  });
  // A run with one of these set (a flag, or a list with a value) reads every
  // flavor folder and refuses --flavor: `tree --install`, `doctor --redact`
  // and `doctor --redact-name`, which implies `--redact`.
  const EVERY_FLAVOR = ["whole_install", "redact", "redact_name"];
  // The tab shown (`showTab`): a new flavor rereads the Character tab only
  // while it is shown.
  let tabShown = "account";

  function takesFlavor(path) {
    const key = JSON.stringify(path);
    const command = offeredCommands.find((c) => c && JSON.stringify(c.path) === key);
    return (
      Boolean(command) && Array.isArray(command.params) &&
      command.params.some((p) => p && p.name === "flavor" && !p.refused)
    );
  }

  // The parameters of one run, with the picked flavor added where it goes.
  function withFlavor(path, params) {
    const given = params || {};
    if (!runFlavor.picked || !takesFlavor(path)) return given;
    if (typeof given.flavor === "string" && given.flavor !== "") return given;
    const set = (value) => value === true || (Array.isArray(value) && value.length > 0);
    if (EVERY_FLAVOR.some((name) => set(given[name]))) return given;
    return Object.assign({}, given, { flavor: runFlavor.picked });
  }

  function startFlavor(flavors, report) {
    if (report && typeof report.flavor_folder === "string" && flavors.includes(report.flavor_folder)) {
      return report.flavor_folder;
    }
    const seen = report && Array.isArray(report.flavors)
      ? report.flavors.filter((f) => f && typeof f.folder === "string" && flavors.includes(f.folder))
      : [];
    const having = seen.filter((f) => typeof f.characters === "number" && f.characters > 0);
    // A place in another flavor that `char list` could not look inside may
    // hold characters too: then no flavor is "the only one with characters".
    const blind = report && Array.isArray(report.not_looked_at)
      ? report.not_looked_at.some((n) => n && n.flavor !== (having[0] && having[0].folder))
      : false;
    if (having.length === 1 && !blind) return having[0].folder;
    const versioned = flavors.find((folder) =>
      seen.some((f) => f.folder === folder && typeof f.version === "string" && f.version !== ""));
    return versioned || flavors[0];
  }

  async function fillRunFlavors(flavors) {
    if (runFlavor.filled) return;
    runFlavor.filled = true;
    const box = byId("run-flavor-box");
    game.folders = flavors.slice();
    if (flavors.length < 2) {
      box.hidden = true;
      showGame();
      runFlavor.settle();
      return;
    }
    // Asked before any flavor is picked: every flavor's characters.
    const reply = await runJson(["char", "list"], { brief: true }, true);
    takeVersions(reply.data);
    const start = startFlavor(flavors, reply.data);
    const picker = byId("run-flavor");
    picker.replaceChildren();
    for (const folder of flavors) {
      const option = make("option", gameName(folder));
      option.value = folder;
      picker.appendChild(option);
    }
    picker.value = start;
    runFlavor.picked = start;
    box.hidden = false;
    showGame();
    runFlavor.settle();
    // The home's status cards are the picked game's.
    drawHomeStatus();
  }

  // ─── the game in the header (M18-03) ───
  // The game being read, named for people: "WoW" and the flavor folder's
  // words, capitalised, then the patch of the version `char list` read from
  // .build.info ("WoW Classic Era" and its patch). Nothing about a flavor is known here:
  // the name is made from whatever folder discovery reported. With several
  // flavors the header's picker shows the names; with one, a line.
  const game = { versions: new Map(), folders: [] };

  function gameName(folder) {
    const named = gameWords(folder);
    // The patch as players say it ("1.60.1"), without the build number.
    const version = (game.versions.get(folder) || "").split(".").slice(0, 3).join(".");
    return visible(version ? named + " \u00b7 " + version : named);
  }

  // The name alone, without the patch (`gameName`'s words, and a character
  // card's line, M18-04). Not yet made visible: its callers do that.
  function gameWords(folder) {
    const words = String(folder).split(/[_\s]+/).filter((w) => w !== "");
    return words.length
      ? "WoW " + words.map((w) => w.charAt(0).toUpperCase() + w.slice(1)).join(" ")
      : String(folder);
  }

  // Each flavor's version from a `char list` report (`flavors`, M16-114).
  function takeVersions(report) {
    if (!report || !Array.isArray(report.flavors)) return;
    for (const f of report.flavors) {
      if (!f || typeof f.folder !== "string" || f.folder === "") continue;
      if (typeof f.version === "string" && f.version !== "") game.versions.set(f.folder, f.version);
      if (!game.folders.includes(f.folder)) game.folders.push(f.folder);
    }
    showGame();
  }

  function showGame() {
    const picker = byId("run-flavor");
    for (const option of picker.options) option.textContent = gameName(option.value);
    const line = byId("game-name");
    const one = game.folders.length === 1 ? game.folders[0] : null;
    line.textContent = one === null ? "" : gameName(one);
    line.hidden = one === null || !byId("run-flavor-box").hidden;
  }

  // ─── the explorer ───

  const explorer = {
    report: null, // the InstallTreeReport
    root: null, // the node of the install root
    flavors: [], // the flavor folders, as discovery reported them
    open: new Set(),
    closedWhileFiltering: new Set(),
    selected: null,
    treeSeq: 0,
    explainSeq: 0,
    gaps: null, // the GapReport, once read
    gapsAsked: null, // the one `filemap gaps` run, shared by the tab and the filter
    gapsError: "", // why the last one failed; the next need asks again
    gapHits: null, // the paths "gaps only" shows, from the install root
    choices: new Map(), // a Verdict choice's value: the filter keys it shows
  };
  // The commands the server offers (`/api/commands`): a Preview is offered
  // only for a view this list allows.
  let offeredCommands = [];

  function explorerSay(text, isError) {
    const node = byId("explorer-status");
    announce(node, text, Boolean(isError));
    node.classList.toggle("error", Boolean(isError));
  }

  // A path from the install root, `/`-separated: "" is the install root, a
  // flavor folder its own name, a file in it `<flavor>/<path>`.
  function keyOf(base, flavor, path) {
    const rel = typeof path === "string" ? path : "";
    if (base === "root") return rel;
    const folder = typeof flavor === "string" ? flavor : "";
    return rel ? folder + "/" + rel : folder;
  }

  function itemKey(item) {
    return keyOf(item.base, item.flavor_folder, item.path);
  }

  // The listed paths of the report: its items and the folders above them
  // (`ancestors`), each with its verdict from Python.
  function listedOf(report) {
    const ancestors = Array.isArray(report.ancestors) ? report.ancestors : [];
    return report.items.concat(ancestors);
  }

  // The first view: the install root open, and the first flavor folder with
  // WTF/ and Interface/AddOns/ open (owner, 2026-10-16).
  function firstOpen(flavor) {
    const open = [""];
    if (flavor) {
      for (const under of ["", "/WTF", "/Interface", "/Interface/AddOns"]) open.push(flavor + under);
    }
    return open;
  }

  // The listed paths as a tree of path segments under the install root. A
  // node no listed path names has no item and no badge; `explain` gives its
  // verdict when it is picked. Each node knows its flavor folder (none for
  // the install root's own entries) and its path inside it, for `explain`.
  function buildTree(report) {
    const rootName = String(report.install_root).split(/[\\/]/).filter(Boolean).pop() || "";
    const flavors = new Set(explorer.flavors);
    const root = { name: rootName, path: "", item: null, children: [], index: new Map(), flavor: null, rel: "" };
    const listed = listedOf(report).map((item) => [itemKey(item), item]);
    listed.sort((a, b) => (a[0] < b[0] ? -1 : a[0] > b[0] ? 1 : 0));
    for (const [key, item] of listed) {
      if (typeof key !== "string" || key === "") continue;
      let treeNode = root;
      let path = "";
      for (const part of key.split("/")) {
        path = path ? path + "/" + part : part;
        let child = treeNode.index.get(part);
        if (!child) {
          const top = path.split("/")[0];
          const inFlavor = flavors.has(top);
          child = {
            name: part,
            path: path,
            item: null,
            children: [],
            index: new Map(),
            flavor: inFlavor ? top : null,
            rel: inFlavor ? path.slice(top.length + 1) : path,
          };
          treeNode.index.set(part, child);
          treeNode.children.push(child);
        }
        treeNode = child;
      }
      treeNode.item = item;
    }
    return root;
  }

  function isFolder(treeNode) {
    return treeNode.children.length > 0 || (treeNode.item !== null && treeNode.item.kind === "folder");
  }

  function filters() {
    return {
      level: byId("level-filter").value,
      text: byId("text-filter").value.trim().toLowerCase(),
      gaps: byId("gaps-only").checked === true,
    };
  }

  // What the Verdict filter groups by: the level, except that links (any
  // level) form their own group, as their badge does.
  function filterKey(verdict) {
    if (!verdict) return "";
    if (verdict.link === true) return "link";
    // A placeholder says another level's label (Python's) and is painted
    // as it: its own choice, not hidden under its row's level.
    if (verdict.placeholder === true) return "placeholder";
    return typeof verdict.level === "string" ? verdict.level : "";
  }

  function matches(treeNode, filter) {
    if (filter.level) {
      const keys = explorer.choices.get(filter.level) || new Set([filter.level]);
      if (!treeNode.item || !keys.has(filterKey(treeNode.item.verdict))) return false;
    }
    if (filter.text && !treeNode.path.toLowerCase().includes(filter.text)) return false;
    if (filter.gaps && !(explorer.gapHits && explorer.gapHits.has(treeNode.path))) return false;
    return true;
  }

  // Which nodes are drawn: all of them without a filter; with one, the
  // matches and the folders that lead to them.
  function shownNodes(root, filter) {
    const keep = new Set();
    const active = Boolean(filter.level || filter.text || filter.gaps);
    let matched = 0;
    function walk(treeNode) {
      const hit = !active || matches(treeNode, filter);
      if (hit && treeNode.item && treeNode.path !== "") matched += 1;
      let any = hit;
      for (const child of treeNode.children) {
        if (walk(child)) any = true;
      }
      if (any) keep.add(treeNode);
      return any;
    }
    walk(root);
    return { keep: keep, active: active, matched: matched };
  }

  function isOpen(treeNode, active) {
    return active ? !explorer.closedWhileFiltering.has(treeNode.path) : explorer.open.has(treeNode.path);
  }

  function drawNode(treeNode, view) {
    // Plain nested lists of buttons (EV-27): no tree role, whose arrow keys
    // the page does not offer. A folder's twisty carries aria-expanded.
    const li = make("li");
    const row = make("div");
    row.className = "row";
    row.dataset.path = treeNode.path;
    if (explorer.selected === treeNode.path) row.classList.add("selected");
    const children = treeNode.children.filter((child) => view.keep.has(child));
    const open = isOpen(treeNode, view.active);
    if (children.length) {
      const twisty = make("button", open ? "▾" : "▸");
      twisty.type = "button";
      twisty.className = "twisty";
      twisty.setAttribute("aria-expanded", open ? "true" : "false");
      twisty.setAttribute("aria-label", (open ? "Close " : "Open ") + visible(treeNode.name));
      twisty.addEventListener("click", () => toggle(treeNode, view.active));
      row.appendChild(twisty);
    } else {
      const gap = make("span");
      gap.className = "twisty-gap";
      row.appendChild(gap);
    }
    const folder = isFolder(treeNode);
    const name = make("button", visible(treeNode.name) + (folder ? "/" : ""));
    name.type = "button";
    name.className = folder ? "name folder" : "name";
    name.title = visible(treeNode.path || treeNode.name);
    name.addEventListener("click", () => select(treeNode));
    row.appendChild(name);
    if (treeNode.item) {
      for (const mark of badges(treeNode.item.verdict, true)) row.appendChild(mark);
      if (treeNode.item.note) {
        const note = make("span", shown(treeNode.item.note));
        note.className = "note";
        row.appendChild(note);
      }
    }
    li.appendChild(row);
    if (children.length && open) {
      const list = make("ul");
      for (const child of children) list.appendChild(drawNode(child, view));
      li.appendChild(list);
    }
    return li;
  }

  // Redraws the tree. A button of the tree that had focus is replaced by
  // the redraw, so focus goes back to the same button (twisty or name) of
  // the row with the same data-path, or to that row's name when its twisty
  // is gone (EV-27).
  function drawTree() {
    const tree = byId("tree");
    const had = document.activeElement;
    let keep = null;
    if (had && had !== tree && tree.contains(had)) {
      const row = had.closest(".row");
      if (row) keep = { path: row.dataset.path, twisty: had.classList.contains("twisty") };
    }
    drawRows(tree);
    if (keep === null) return;
    for (const row of tree.querySelectorAll(".row")) {
      if (row.dataset.path !== keep.path) continue;
      const again = (keep.twisty && row.querySelector(".twisty")) || row.querySelector(".name");
      if (again) again.focus();
      return;
    }
  }

  function drawRows(tree) {
    tree.replaceChildren();
    if (!explorer.root) return;
    const filter = filters();
    if (filter.gaps && !explorer.gapHits) {
      if (explorer.gapsAsked) explorerSay("Reading the file-map gaps…", false);
      else explorerSay(explorer.gapsError, Boolean(explorer.gapsError));
      return;
    }
    const view = shownNodes(explorer.root, filter);
    if (view.active && !view.keep.has(explorer.root)) {
      explorerSay("Nothing matches.", false);
      return;
    }
    tree.appendChild(drawNode(explorer.root, view));
    const total = listedOf(explorer.report).length;
    explorerSay(view.active ? view.matched + " of " + total + " paths match." : total + " paths.", false);
  }

  function toggle(treeNode, active) {
    const set = active ? explorer.closedWhileFiltering : explorer.open;
    const has = set.has(treeNode.path);
    if (has) set.delete(treeNode.path);
    else set.add(treeNode.path);
    drawTree();
  }

  // The Verdict filter's choices, from the data: one per distinct label
  // Python gives, so paths that read the same share a choice (a placeholder
  // reads as `no` does, and is shown with it). This groups on Python's
  // words, not on a rule here. A choice's value is one of its filter keys,
  // the last in sort order; `explorer.choices` maps it to all of them.
  function fillLevels(report) {
    const select = byId("level-filter");
    const chosen = select.value;
    const byLabel = new Map();
    for (const item of listedOf(report)) {
      const key = filterKey(item.verdict);
      if (!key) continue;
      const label = labelOf(item.verdict);
      if (!byLabel.has(label)) byLabel.set(label, new Set());
      byLabel.get(label).add(key);
    }
    explorer.choices = new Map();
    while (select.options.length > 1) select.remove(1);
    for (const [label, keys] of byLabel) {
      const value = [...keys].sort().pop();
      explorer.choices.set(value, keys);
      const option = make("option", label);
      option.value = value;
      select.appendChild(option);
    }
    select.value = explorer.choices.has(chosen) ? chosen : "";
  }

  // With several flavor folders, a picker that opens one of them as the
  // first view opens the first.
  function fillFlavors(flavors) {
    const picker = byId("flavor");
    picker.replaceChildren();
    const none = make("option", "choose one");
    none.value = "";
    picker.appendChild(none);
    for (const folder of flavors) {
      const option = make("option", visible(folder));
      option.value = folder;
      picker.appendChild(option);
    }
    byId("flavor-box").hidden = flavors.length < 2;
  }

  function clearDetail() {
    explorer.selected = null;
    // A reply to an earlier pick is dropped.
    explorer.explainSeq += 1;
    byId("explain-title").textContent = "Pick a file or folder";
    byId("explain-path").textContent = "";
    byId("explain-verdict").replaceChildren();
    byId("explain-facts").replaceChildren();
    byId("explain-snapshot").replaceChildren();
    byId("explain-hints").replaceChildren();
    byId("explain-preview").replaceChildren();
    explainSay("", false);
  }

  function explainSay(text, isError) {
    const node = byId("explain-status");
    announce(node, text, Boolean(isError));
    node.classList.toggle("error", Boolean(isError));
  }

  async function loadTree() {
    const seq = ++explorer.treeSeq;
    explorer.root = null;
    explorer.report = null;
    byId("tree").replaceChildren();
    byId("tree-root").textContent = "";
    clearDetail();
    explorerSay("Reading the install…", false);
    const reply = await runJson(["tree"], { whole_install: true, explain: true });
    if (seq !== explorer.treeSeq) return;
    if (reply.error) {
      explorerSay(shown(reply.error), true);
      runFlavor.settle();
      return;
    }
    const report = reply.data;
    if (!report || !Array.isArray(report.items) || !Array.isArray(report.flavor_folders)) {
      explorerSay("wowlab tree printed something this page does not know.", true);
      runFlavor.settle();
      return;
    }
    explorer.report = report;
    explorer.flavors = report.flavor_folders.filter((f) => typeof f === "string" && f !== "");
    explorer.root = buildTree(report);
    explorer.open = new Set(firstOpen(explorer.flavors[0]));
    explorer.closedWhileFiltering = new Set();
    byId("tree-root").textContent = shown(report.install_root);
    fillFlavors(explorer.flavors);
    fillRunFlavors(explorer.flavors);
    fillLevels(report);
    drawTree();
    patchDayTreeRead();
    const notes = [];
    if (report.truncated) notes.push("The list stopped at its size limit.");
    if (Array.isArray(report.errors) && report.errors.length) {
      notes.push(report.errors.length + " path(s) could not be read.");
    }
    if (notes.length) explorerSay(byId("explorer-status").textContent + " " + notes.join(" "), false);
  }

  function markSelected() {
    for (const row of byId("tree").querySelectorAll(".row")) {
      const on = row.dataset.path === explorer.selected;
      row.classList.toggle("selected", on);
    }
  }

  function fact(list, label, value) {
    if (typeof value !== "string" || value === "") return;
    list.appendChild(make("dt", label));
    list.appendChild(make("dd", shown(value)));
  }

  // ─── the detail pane: hints and Preview ───

  // A hint: Python's command line, quoted for its own shell, shown with the
  // home folder as "~" and copied exactly as Python wrote it. Nothing here
  // runs it.
  function hintNode(hint) {
    const box = make("div");
    box.className = "hint";
    const line = make("code", shown(hint.command));
    line.className = "hint-command";
    box.appendChild(line);
    // Which shell's quoting it is in: Python's word, and its words for it.
    const label =
      typeof hint.shell_label === "string" && hint.shell_label ? " (" + visible(hint.shell_label) + ")" : "";
    const shell = make("span", "Shell: " + visible(String(hint.shell || "")) + label);
    shell.className = "hint-shell";
    box.appendChild(shell);
    box.appendChild(copyButton(hint.command, "Copy this command"));
    if (typeof hint.does === "string" && hint.does) {
      const does = make("p", shown(hint.does));
      does.className = "hint-does";
      box.appendChild(does);
    }
    return box;
  }

  // A Copy button that puts `text` on the clipboard exactly as given.
  function copyButton(text, label) {
    const copy = make("button", "Copy");
    copy.type = "button";
    copy.className = "copy";
    copy.setAttribute("aria-label", label);
    copy.addEventListener("click", async () => {
      let done = false;
      try {
        if (window.navigator && window.navigator.clipboard) {
          await window.navigator.clipboard.writeText(text);
          done = true;
        }
      } catch (_) {
        done = false;
      }
      const words = done ? "Copied" : "Copy did not work in this browser; use Copy in another browser";
      copy.textContent = words;
      // Every Copy reports to one shared status line, which keeps the words
      // until the next Copy (EV-27). It is emptied first, so the same words
      // twice are announced twice. Only "Copied" on the button goes back.
      const status = byId("copy-status");
      status.textContent = "";
      setTimeout(() => {
        status.textContent = words;
      }, 50);
      if (done) {
        setTimeout(() => {
          if (copy.textContent === words) copy.textContent = "Copy";
        }, 2000);
      }
    });
    return copy;
  }

  function drawHints(hints) {
    const box = byId("explain-hints");
    box.replaceChildren();
    const usable = (Array.isArray(hints) ? hints : []).filter(
      (h) => h && typeof h.command === "string" && h.command !== "",
    );
    if (!usable.length) return;
    box.appendChild(make("h3", "Commands to copy"));
    const note = make(
      "p",
      "Run them yourself in a terminal. Reading never changes anything. Eighteen commands can change game files; each shows a plan and runs only when you confirm, after a snapshot.",
    );
    note.className = "hint-note";
    box.appendChild(note);
    // The line on screen writes the home folder as "~"; Copy gives Python's.
    if (usable.some((h) => shortHome(h.command) !== h.command)) {
      const tilde = make("p", "On screen, ~ stands for your home folder; Copy gives the full line.");
      tilde.className = "hint-note";
      box.appendChild(tilde);
    }
    for (const hint of usable) box.appendChild(hintNode(hint));
  }

  function samePath(a, b) {
    return Array.isArray(a) && Array.isArray(b) && a.length === b.length && a.every((x, i) => x === b[i]);
  }

  // Whether the server offers a view's run, by the command list it sent:
  // the command is listed and not excluded, and every parameter the view
  // sets is one the command declares and does not refuse.
  function offered(view) {
    if (!view || !Array.isArray(view.command) || !view.params || typeof view.params !== "object") return false;
    const command = offeredCommands.find((c) => samePath(c.path, view.command));
    // A command of the confirm step runs from the Commands tab only.
    if (!command || command.excluded || command.confirm) return false;
    const params = Array.isArray(command.params) ? command.params : [];
    for (const name of Object.keys(view.params)) {
      const param = params.find((p) => p.name === name);
      if (!param || param.refused) return false;
      if (typeof view.params[name] !== "string") return false;
    }
    return true;
  }

  // The Preview of an entry is its first view or nothing: a first view the
  // server refuses is not replaced by the next one.
  function drawPreview(data, seq) {
    const box = byId("explain-preview");
    box.replaceChildren();
    const views = Array.isArray(data.views) ? data.views : [];
    const view = views[0];
    if (!offered(view)) {
      if (!views.length && typeof data.views_note === "string" && data.views_note) {
        const note = make("p", shown(data.views_note));
        note.className = "preview-note";
        box.appendChild(note);
      }
      return;
    }
    const head = make("div");
    head.className = "preview-head";
    const button = make("button", "Preview");
    button.type = "button";
    button.className = "preview";
    head.appendChild(button);
    const what = make("span", "wowlab " + visible(view.command.join(" ")) + ": " + shown(String(view.does || "")));
    what.className = "preview-does";
    head.appendChild(what);
    box.appendChild(head);
    const out = make("div");
    out.className = "preview-out";
    box.appendChild(out);
    const command = view.command.slice();
    const params = Object.assign({}, view.params);
    button.addEventListener("click", async () => {
      if (button.disabled) return;
      button.disabled = true;
      out.replaceChildren(make("p", "Running wowlab " + visible(command.join(" ")) + "…"));
      const reply = await runJson(command, params);
      if (seq !== explorer.explainSeq) return;
      button.disabled = false;
      out.replaceChildren();
      if (reply.error) {
        const error = make("p", shown(reply.error));
        error.className = "preview-error";
        out.appendChild(error);
        return;
      }
      out.appendChild(previewTree(reply.data));
    });
  }

  async function select(treeNode) {
    const report = explorer.report;
    if (!report) return;
    explorer.selected = treeNode.path;
    markSelected();
    const seq = ++explorer.explainSeq;
    byId("explain-title").textContent = visible(treeNode.name) + (isFolder(treeNode) ? "/" : "");
    // Focus moves to what was picked, so the details are the next Tab stops
    // rather than the rest of the tree (EV-27).
    byId("explain-title").focus();
    byId("explain-path").textContent = visible(treeNode.path);
    byId("explain-verdict").replaceChildren();
    byId("explain-facts").replaceChildren();
    byId("explain-snapshot").replaceChildren();
    byId("explain-hints").replaceChildren();
    byId("explain-preview").replaceChildren();
    explainSay("Asking wowlab explain…", false);
    const target = treeNode.path ? report.install_root + sep + treeNode.path.split("/").join(sep) : report.install_root;
    const params = { path: target, root: report.install_root };
    if (treeNode.flavor) params.flavor = treeNode.flavor;
    // Partial: `explain` exits 1 for a path that matches nothing (M16-18),
    // and its report still says why. Any other error prints an error report
    // (no `result`) in place of it: the pane shows the error then.
    const reply = await runJson(["explain"], params, true);
    if (seq !== explorer.explainSeq) return;
    if (reply.error && !(reply.data && reply.data.result)) {
      explainSay(shown(reply.error), true);
      return;
    }
    const data = reply.data || {};
    const result = data.result || {};
    const verdict = byId("explain-verdict");
    if (data.verdict) {
      const marks = make("div");
      marks.className = "marks";
      for (const mark of badges(data.verdict, false)) marks.appendChild(mark);
      verdict.appendChild(marks);
      verdict.appendChild(make("p", shown(data.verdict.words)));
    }
    const facts = byId("explain-facts");
    const entry = result.entry;
    // `plain` is the row's text without Markdown; an older wowlab sends none.
    const plain = data.plain || entry || {};
    if (entry) {
      fact(facts, "What it is", plain.what);
      fact(facts, "Who writes it, and when", plain.written_by);
      fact(facts, "File-map row", entry.id);
    } else {
      fact(facts, "Why it is unknown", result.reason);
    }
    // The snapshot facts, in Python's words (`snapshot.words`), verbatim.
    const words = data.snapshot ? data.snapshot.words : null;
    if (typeof words === "string" && words) {
      const snap = byId("explain-snapshot");
      const label = make("span", "Snapshots");
      label.className = "snapshot-label";
      snap.appendChild(label);
      snap.appendChild(make("span", shown(words)));
    }
    drawHints(data.hints);
    drawPreview(data, seq);
    explainSay("", false);
  }

  byId("flavor").addEventListener("change", () => {
    const folder = byId("flavor").value;
    if (!explorer.root || !explorer.flavors.includes(folder)) return;
    for (const path of firstOpen(folder)) explorer.open.add(path);
    // Return to the blank choice, so picking the same folder again reopens it.
    byId("flavor").value = "";
    drawTree();
  });
  byId("level-filter").addEventListener("change", () => {
    explorer.closedWhileFiltering = new Set();
    drawTree();
  });
  byId("text-filter").addEventListener("input", () => {
    explorer.closedWhileFiltering = new Set();
    drawTree();
  });
  byId("gaps-only").addEventListener("change", async () => {
    explorer.closedWhileFiltering = new Set();
    const pending = byId("gaps-only").checked && !explorer.gaps ? loadGaps() : null;
    drawTree();
    if (pending) {
      await pending;
      drawTree();
    }
  });

  // ─── the preview: the JSON a view printed, as a read-only tree ───
  // Drawn at once, with no listener, up to PREVIEW_NODES keys and values;
  // an object or array is a <details> the player opens. Every key and value
  // goes in through textContent, quoted as JSON.

  const PREVIEW_NODES = 3000;

  function previewTree(value) {
    const box = make("div");
    box.className = "jt preview-tree";
    const budget = { left: PREVIEW_NODES, skipped: 0 };
    const root = previewNode(null, value, budget);
    const kind = jtKind(value);
    if (kind === "object" || kind === "array") root.open = true;
    box.appendChild(root);
    if (budget.skipped) {
      const more = make("p", budget.skipped + " more keys and values are not drawn here; the Commands tab shows the whole output.");
      more.className = "jt-count";
      box.appendChild(more);
    }
    return box;
  }

  // How many keys and values `value` holds, itself included: what a cut
  // leaves out.
  function previewCount(value) {
    const kind = jtKind(value);
    if (kind !== "object" && kind !== "array") return 1;
    let n = 1;
    for (const child of kind === "array" ? value : Object.values(value)) n += previewCount(child);
    return n;
  }

  function previewNode(key, value, budget) {
    budget.left -= 1;
    const kind = jtKind(value);
    if (kind !== "object" && kind !== "array") {
      const row = make("div");
      row.className = "jt-leaf";
      if (key !== null) row.appendChild(jtKey(key));
      // A path in a value shows the home folder as "~", as the pane does.
      row.appendChild(jtScalar(kind === "string" ? shortHome(value) : value));
      return row;
    }
    const entries = kind === "array" ? value.map((item, i) => [i, item]) : Object.entries(value);
    const node = make("details");
    node.className = "jt-node";
    const summary = make("summary");
    if (key !== null) summary.appendChild(jtKey(key));
    const count = make("span", (kind === "array" ? "[" : "{") + entries.length + (kind === "array" ? "]" : "}"));
    count.className = "jt-count";
    summary.appendChild(count);
    node.appendChild(summary);
    const box = make("div");
    box.className = "jt-children";
    node.appendChild(box);
    for (let i = 0; i < entries.length; i++) {
      if (budget.left <= 0) {
        for (let j = i; j < entries.length; j++) budget.skipped += previewCount(entries[j][1]);
        break;
      }
      box.appendChild(previewNode(entries[i][0], entries[i][1], budget));
    }
    return node;
  }

  // ─── the gaps tab: `filemap gaps --json` ───

  // The one `filemap gaps` run, read when the tab or "gaps only" first
  // needs it.
  function loadGaps() {
    if (!explorer.gapsAsked) {
      explorer.gapsAsked = (async () => {
        explorer.gapsError = "";
        gapsSay("Looking for paths the file map does not describe…", false);
        const reply = await runJson(["filemap", "gaps"], {});
        const report = reply.data;
        if (reply.error || !report || !Array.isArray(report.groups)) {
          explorer.gapsAsked = null;
          explorer.gapsError = reply.error
            ? shown(reply.error)
            : "wowlab filemap gaps printed something this page does not know.";
          gapsSay(explorer.gapsError, true);
          return;
        }
        explorer.gaps = report;
        explorer.gapHits = gapHits(report);
        drawGaps(report);
      })();
    }
    return explorer.gapsAsked;
  }

  function gapsSay(text, isError) {
    const node = byId("gaps-status");
    announce(node, text, Boolean(isError));
    node.classList.toggle("error", Boolean(isError));
  }

  function listOf(value) {
    return Array.isArray(value) ? value : [];
  }

  // What "gaps only" shows: the places in `groups` and `catch_all`, and the
  // links, by their path from the install root (with their ancestors, as
  // every filter draws them).
  function gapHits(report) {
    const hits = new Set();
    for (const group of listOf(report.groups).concat(listOf(report.catch_all))) {
      for (const place of Array.isArray(group.gaps) ? group.gaps : []) {
        hits.add(keyOf(group.base, place.flavor_folder, place.path));
      }
    }
    for (const link of listOf(report.links)) {
      if (typeof link === "string") hits.add(link);
    }
    return hits;
  }

  // A count with a comma every three digits, as the CLI writes it
  // (`f"{n:,}"`), whatever the browser's locale.
  function grouped(n) {
    return String(n).replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  }

  // "1 file", "1,024 bytes": `word` with its leading space.
  function pluralWord(n, word) {
    return grouped(n) + word + (n === 1 ? "" : "s");
  }

  // A group's counts, from its numbers; no path in them.
  function groupCounts(group) {
    const parts = [];
    if (group.kind === "file") {
      parts.push(pluralWord(group.bytes, " byte"));
    } else if (group.kind === "link") {
      parts.push("link, not followed");
    } else if (group.kind === "folder") {
      parts.push(pluralWord(group.files, " file"), pluralWord(group.bytes, " byte"));
      if (group.folders) parts.push(pluralWord(group.folders, " folder"));
      if (group.links) parts.push(pluralWord(group.links, " link") + " not followed");
      if (group.other) parts.push(grouped(group.other) + " other");
    } else {
      parts.push("not a file, folder or link; never opened");
    }
    if (group.places > 1) parts.push("in " + grouped(group.places) + " places");
    if (group.entry_id) parts.push("row " + visible(group.entry_id));
    if (group.note) parts.push(visible(group.note));
    return parts.join(", ");
  }

  function placeCounts(place) {
    const parts = [];
    if (place.files) parts.push(pluralWord(place.files, " file"));
    parts.push(pluralWord(place.bytes, " byte"));
    if (place.folders) parts.push(pluralWord(place.folders, " folder"));
    if (place.links) parts.push(pluralWord(place.links, " link") + " not followed");
    if (place.other) parts.push(grouped(place.other) + " other");
    return parts.join(", ");
  }

  // One group: its header names the parent folder's row and the place's
  // own name, never the parent's path (an account, realm or character
  // folder), as `filemap gaps` prints it. Its places are inside.
  function gapGroup(group, catchAll) {
    const box = make("details");
    box.className = catchAll ? "gap-group gap-catch-all" : "gap-group";
    const head = make("summary");
    head.className = "gap-head";
    const parent = group.parent_entry_id ? "[" + visible(group.parent_entry_id) + "]" : "(install root)";
    const slash = group.kind === "folder" ? "/" : "";
    head.textContent = parent + " " + visible(group.name) + slash + "  " + groupCounts(group);
    box.appendChild(head);
    const list = make("ul");
    list.className = "gap-places";
    for (const place of Array.isArray(group.gaps) ? group.gaps : []) {
      const key = keyOf(group.base, place.flavor_folder, place.path);
      const item = make("li");
      item.className = "gap-place";
      item.dataset.path = key;
      const where = make("code", visible(key));
      item.appendChild(where);
      item.appendChild(make("span", "  " + placeCounts(place)));
      const examples = Array.isArray(place.examples) ? place.examples : [];
      if (examples.length) {
        const inside = make("ul");
        inside.className = "gap-examples";
        for (const example of examples) inside.appendChild(make("li", visible(String(example))));
        item.appendChild(inside);
      }
      list.appendChild(item);
    }
    box.appendChild(list);
    return box;
  }

  function gapSection(body, title, intro) {
    const section = make("section");
    section.className = "gap-section panel";
    section.appendChild(make("h3", title));
    if (intro) {
      const p = make("p", intro);
      p.className = "gap-intro";
      section.appendChild(p);
    }
    body.appendChild(section);
    return section;
  }

  function drawGaps(report) {
    const body = byId("gaps-body");
    body.replaceChildren();
    const groups = listOf(report.groups);
    const catchAll = listOf(report.catch_all);
    const notEntered = listOf(report.not_entered);
    const links = listOf(report.links);
    const errors = listOf(report.errors);
    const notes = [];
    if (report.truncated) notes.push("The walk stopped at a bound: there may be thin spots it did not reach.");
    if (errors.length) notes.push(pluralWord(errors.length, " path") + " could not be read (listed below).");
    gapsSay(notes.join(" "), false);

    // With no groups, the links the walk did not follow are said, as
    // `filemap gaps` says them: what they point at was not checked.
    let noneText = "None: every path the walk reached has a row";
    if (links.length) {
      noneText +=
        "; " + pluralWord(links.length, " link") + " met and not followed (listed below), " +
        "so what they point at, a linked WTF/ for one, was not checked";
    }
    const none = gapSection(body, "Paths with no file-map row",
      groups.length
        ? pluralWord(report.files, " file") + ", " + pluralWord(report.bytes, " byte") + ", in " + pluralWord(groups.length, " group") + "."
        : noneText + ".");
    for (const group of groups) none.appendChild(gapGroup(group, false));
    if (catchAll.length) {
      const only = gapSection(body, "Described only by a catch-all row",
        pluralWord(report.catch_all_files, " file") + ", " + pluralWord(report.catch_all_bytes, " byte") + ".");
      for (const group of catchAll) only.appendChild(gapGroup(group, true));
    }
    if (notEntered.length) {
      const section = gapSection(body, "Not entered", "Folders a row labels whole; the walk did not look inside.");
      // By row, as `filemap gaps` prints them: one folder on its line, more
      // as a count that opens to the list.
      const byRow = new Map();
      for (const item of notEntered) {
        const row = String(item.entry_id || "");
        if (!byRow.has(row)) byRow.set(row, []);
        byRow.get(row).push(item);
      }
      const list = make("ul");
      const folderLine = (item, prefix) => {
        const key = keyOf(item.base, item.flavor_folder, item.path);
        const li = make("li");
        li.className = "gap-not-entered";
        li.dataset.path = key;
        if (prefix) li.appendChild(make("span", prefix));
        li.appendChild(make("code", visible(key) + "/"));
        return li;
      };
      for (const [row, items] of byRow) {
        const tag = "[" + visible(row) + "] ";
        if (items.length === 1) {
          list.appendChild(folderLine(items[0], tag));
          continue;
        }
        const li = make("li");
        const box = make("details");
        box.appendChild(make("summary", tag + pluralWord(items.length, " folder")));
        const inner = make("ul");
        for (const item of items) inner.appendChild(folderLine(item, ""));
        box.appendChild(inner);
        li.appendChild(box);
        list.appendChild(li);
      }
      section.appendChild(list);
    }
    if (links.length) {
      const section = gapSection(body, "Links met and not followed", "What they point at was not checked.");
      const list = make("ul");
      for (const link of links) {
        if (typeof link !== "string") continue;
        const li = make("li");
        li.className = "gap-link";
        li.dataset.path = link;
        li.appendChild(make("code", visible(link)));
        list.appendChild(li);
      }
      section.appendChild(list);
    }
    if (errors.length) {
      const section = gapSection(body, "Could not be read", null);
      const list = make("ul");
      for (const error of errors) {
        list.appendChild(make("li", visible(String(error.path)) + ": " + shown(String(error.error))));
      }
      section.appendChild(list);
    }
  }

  // ─── the character tab (M14-08, §16.3) ───
  // A picker from `char list --json --brief` (no records: the picker needs
  // none), latest-written first, and for the
  // character picked, a header and its gear from `char gear --json`. The
  // header's class, race and spec names are the report's `names`, read by
  // the CLI from game tables already cached for the client; this script
  // holds none, and shows the id when a name is missing. Every
  // name and colour comes from the report: a slot's name is its `slot_name`,
  // an item's is its `name`, and its colour is a class built from its
  // `colour` code (`colourClass`) that the server's stylesheet paints from
  // the slot table. This script holds no slot table and no quality table.
  // The keys and macros panels (M14-09) lay out `char binds --json` and
  // `char macros --json` for the same character: every word about a key or
  // a macro (what a key does, whether the sources agree, where a macro may
  // sit, a finding) is the report's, and the two filters read the report's
  // own fields (`disagrees`, `findings`). The history panel (M17-03) lays
  // out `char history --json`. Those five read commands are the only ones
  // this tab runs, and nothing in it edits anything.
  // The character page (M18-05, docs/design/COMPANION.md) lays the same
  // reports out for a player: a header (the level tile in the class colour,
  // the name, race and class named as the cards name them, the item level,
  // the professions and when it was last played), the gear as the character
  // sheet places it, one Timeline of the saves (M25-13: the Progress card
  // and What changed merged), and the professions of the character's card (`char list
  // --summary`, read for All characters) as chips. Since M25-07 the page has
  // no action bar and runs `char binds` only for Keybinds; its saved armory
  // profile (`blizzard show`, no request to the armory) gives the banner its
  // portrait and one line under the gear when the armory's gear differs.
  // Where this comes from lists the files and the armory save; the Keys and
  // Macros panels are shown by Keybinds.

  // The Twink panel (M22-06): the picked character's params, bumped by every
  // twink run so a late reply draws nothing, and the candidate whose Wowhead
  // page the panel's one Wowhead link opens.
  const twink = { params: null, seq: 0, opened: null };
  // The twink gaps on the paperdoll (M25-12): the last panel drawn, each
  // paperdoll slot's row by slot number (drawGear fills it), the marks put
  // on them, and the slot whose items the side panel shows.
  const gaps = { panel: null, rows: new Map(), marks: [], open: null };

  const character = {
    asked: null, // the one `char list` run; asked again after a failure
    entries: [], // its characters, latest-written first
    flavor: null, // the flavor folder it read
    // The character the Account tab opened (M17-01): its account, realm or
    // digits folder and folder name, picked once the list is read.
    want: null,
    seq: 0, // bumped by every pick, so a reply that arrives late draws nothing
    // Bumped by every open from the home (`openCharacter`, `openKept`), a
    // pick in the picker and every other tab shown: an open still waiting
    // for the list stops when it moved (code review of #573).
    opening: 0,
    binds: null, // the picked character's CharBindsReport, for the keys filters
    // The pick whose keys were asked for (`char binds` runs only for
    // Keybinds, M25-07), and the pick whose reads all finished.
    keysAsked: 0,
    done: 0,
    macros: null, // its CharMacrosReport, for the findings filter
    entry: null, // the picked character's `char list` row
    gear: null, // its CharGearReport, once read: the header is drawn from it
    // The `kept_in_backups` row of a character kept only in a backup, while
    // its page is shown (M18-06); null for a character in the game folder.
    kept: null,
    // The params the picked character's reads were run with, for Copy for
    // WoWSims (M21-08); null for a character kept only in a backup.
    params: null,
    simSeq: 0, // bumped by every export asked for and every clear
    simcSeq: 0, // bumped by every SimulationCraft profile asked for and every clear (M25-36)
    adviseSeq: 0, // bumped by every packet or check asked for and every clear (M25-20)
    // What `char list` said on stderr when it exited with an error (a row it
    // could not read, a place it could not look inside): the status line
    // keeps it while characters are read.
    note: "",
  };

  function charSay(text, isError) {
    // Keybinds shares the pick (M25-19): its status line says the same.
    for (const id of ["char-status", "kb-status"]) {
      const node = byId(id);
      announce(node, text, Boolean(isError));
      node.classList.toggle("error", Boolean(isError));
    }
  }

  function charNote() {
    charSay(character.note, Boolean(character.note));
  }

  // A file time (`mtime_ns`) in the browser's local time, written as the
  // CLI's text writes it, without the offset.
  function localTime(ns) {
    if (typeof ns !== "number" || !Number.isFinite(ns)) return "time unknown";
    const when = new Date(Math.floor(ns / 1e6));
    if (Number.isNaN(when.getTime())) return "time unknown";
    const two = (n) => String(n).padStart(2, "0");
    return (
      when.getFullYear() + "-" + two(when.getMonth() + 1) + "-" + two(when.getDate()) + " " +
      two(when.getHours()) + ":" + two(when.getMinutes()) + ":" + two(when.getSeconds())
    );
  }

  // A character folder with no WowLab.lua (`no_lab_record`, M16-35): listed,
  // never picked, so it gets no record panels.
  function bare(entry) {
    return Boolean(entry) && entry.no_lab_record !== null && entry.no_lab_record !== undefined;
  }

  // Whether `entry` is the character the Account tab asked to open.
  // The flavor counts when both name one: the same folders in another
  // flavor are another character.
  function isWanted(entry, want) {
    const asked = want === undefined ? character.want : want;
    if (!asked) return false;
    if (asked.flavor && typeof entry.flavor === "string" && entry.flavor && entry.flavor !== asked.flavor) {
      return false;
    }
    return entry.account === asked.account && entry.realm_folder === asked.realm_folder && entry.label === asked.label;
  }

  // A row `char gear` can be asked about: read, with its folders named.
  function readable(entry) {
    return (
      Boolean(entry) && !bare(entry) && (entry.error === null || entry.error === undefined) &&
      typeof entry.label === "string" && typeof entry.realm_folder === "string" && typeof entry.account === "string"
    );
  }

  // Latest-written first; rows with no time last; a tie in time by the
  // newest record schema (`record_schema`; rows without one after it), then
  // by account and folder.
  function latestFirst(entries) {
    const num = (v) => (typeof v === "number" ? v : null);
    const path = (e) => String(e.account) + "/" + String(e.realm_folder) + "/" + String(e.label);
    const newestFirst = (x, y) => {
      if (x === y) return 0;
      if (x === null) return 1;
      if (y === null) return -1;
      return y - x;
    };
    return entries.slice().sort((a, b) => {
      const byTime = newestFirst(num(a.mtime_ns), num(b.mtime_ns));
      if (byTime) return byTime;
      const bySchema = newestFirst(num(a.record_schema), num(b.record_schema));
      if (bySchema) return bySchema;
      return path(a) < path(b) ? -1 : path(a) > path(b) ? 1 : 0;
    });
  }

  // The character's name (M18-05: no file time), with the game when the
  // list spans several, and its realm (or digits) folder and account only
  // when another row has the same name.
  function pickLabel(entry, counts, games) {
    let text = visible(String(entry.label));
    if (games && typeof entry.flavor === "string" && entry.flavor) text += " · " + visible(gameWords(entry.flavor));
    if (counts.get(entry.label) > 1) {
      text += " (" + visible(String(entry.realm_folder)) + ", account " + visible(String(entry.account)) + ")";
    }
    // A <Realm>/<First> folder (`first_name_folder`): the lab-addon never
    // writes there, so the label names the folder's shape instead.
    if (bare(entry)) return text + (entry.no_lab_record.first_name_folder === true ? ": <Realm>/<First> folder" : ": no lab record");
    if (!readable(entry)) return text + ": not read";
    return text;
  }

  function loadCharacters() {
    if (!character.asked) {
      const asked = (async () => {
        charSay("Reading the lab-addon's files…", false);
        // The header's flavor is known first, so the list is that flavor's.
        await runFlavor.ready;
        const reply = await runJson(["char", "list"], { brief: true }, true);
        // Another flavor was picked while this one was read.
        if (character.asked !== asked) return;
        const report = reply.data;
        if (!report || !Array.isArray(report.characters)) {
          character.asked = null;
          charSay(reply.error ? shown(reply.error) : "wowlab char list printed something this page does not know.", true);
          return;
        }
        character.note = reply.error ? shown(reply.error) : "";
        fillPicker(report);
      })();
      character.asked = asked;
    }
    return character.asked;
  }

  function fillPicker(report) {
    const picker = byId("char-picker");
    picker.replaceChildren();
    character.flavor = typeof report.flavor_folder === "string" ? report.flavor_folder : null;
    character.entries = latestFirst(report.characters.filter((e) => e && typeof e === "object"));
    const counts = new Map();
    for (const entry of character.entries) counts.set(entry.label, (counts.get(entry.label) || 0) + 1);
    const flavors = new Set(character.entries.map((e) => (typeof e.flavor === "string" ? e.flavor : "")).filter((f) => f));
    const games = flavors.size > 1;
    character.entries.forEach((entry, at) => {
      const option = make("option", pickLabel(entry, counts, games));
      option.value = String(at);
      if (!readable(entry)) {
        option.disabled = true;
        if (typeof entry.error === "string") option.title = shown(entry.error);
      }
      picker.appendChild(option);
    });
    const asked = character.want;
    const wanted = character.entries.findIndex((e) => readable(e) && isWanted(e));
    character.want = null;
    const first = wanted >= 0 ? wanted : character.entries.findIndex(readable);
    picker.disabled = first < 0;
    kbFillPicker();
    // The Account tab asked for a character this list does not hold: no
    // other one is read in its place (`openCharacter` says why).
    if (asked && wanted < 0) return;
    if (first < 0 && character.note) {
      charNote();
      return;
    }
    if (first < 0) {
      const saved = character.entries.filter((e) => !bare(e));
      charSay(
        saved.length
          ? "No character's file here could be read."
          : "wowlab char list found no character folder with a lab-addon save. Run it in a terminal for what to do.",
        false,
      );
      return;
    }
    charNote();
    picker.value = String(first);
    pickCharacter(character.entries[first]);
  }

  // Another flavor in the header: what was read or planned for the last one
  // goes, and the Character tab, when it is shown, reads the new one.
  byId("run-flavor").addEventListener("change", () => switchRunFlavor(byId("run-flavor").value));

  function switchRunFlavor(folder) {
    if (!explorer.flavors.includes(folder) || folder === runFlavor.picked) return;
    byId("run-flavor").value = folder;
    runFlavor.picked = folder;
    clearConfirm();
    character.seq += 1;
    character.asked = null;
    character.entries = [];
    character.flavor = null;
    character.note = "";
    byId("char-picker").replaceChildren();
    clearCharacter();
    charSay("", false);
    if (tabShown === "character" || tabShown === "keybinds") loadCharacters();
    // The crew book is the new flavor's: what was shown of the old one goes.
    crew.report = null;
    crew.side = null;
    crew.offset = 0;
    crew.listSeq += 1;
    crew.matchSeq += 1;
    byId("crew-matches").hidden = true;
    byId("crew-matches-lines").replaceChildren();
    closeCrewPlayer();
    if (tabShown === "crew") loadCrew();
    // The Practice tab reads the new flavor's logs (M22-20).
    resetPractice();
    // The Economy tab syncs the new flavor's Auctionator file (M25-35).
    resetEconomy();
    drawHomeStatus();
  }

  byId("char-picker").addEventListener("change", () => {
    character.opening += 1;
    const at = byId("char-picker").value;
    if (!/^[0-9]+$/.test(at)) return;
    const entry = character.entries[Number(at)];
    if (readable(entry)) pickCharacter(entry);
  });

  // The one pick handler: it clears the panels, then asks for the gear,
  // the keys, the macros and the history of the character picked, one run after
  // the other, each drawn when its reply comes and only if no later pick was
  // made since (`seq`). One run at a time: a pick never holds more than one
  // of the server's few run slots (`MAX_CONCURRENT_RUNS`, 503 `busy` past
  // them), and a pick left behind stops after the run it is waiting for.
  async function pickCharacter(entry) {
    const seq = ++character.seq;
    clearCharacter();
    character.entry = entry;
    kbPicked(entry);
    byId("char-header").replaceChildren(charTitle(visible(entry.label)));
    charSay("Reading the gear, macros and history of " + visible(entry.label) + "…", false);
    // `--character` takes `<realm or digits folder>/<character folder>`.
    const params = { character: entry.realm_folder + "/" + entry.label, account: entry.account };
    // The flavor the list read, else (every flavor listed) the row's own.
    const flavor = character.flavor || (typeof entry.flavor === "string" && entry.flavor ? entry.flavor : null);
    if (flavor) params.flavor = flavor;
    character.params = params;
    byId("char-advise-button").hidden = false;
    // The Twink panel's run is the reader's choice (M22-06): kept until then.
    twink.params = Object.assign({}, params);
    byId("char-twink-show").disabled = false;
    byId("char-talent-show").disabled = false;
    byId("char-spells-show").disabled = false; // M25-31
    // The saved armory profile (M25-07): read after the rest, never fetched.
    charBnetFor(entry.label, flavor ? { flavor: flavor } : {});
    artPaint();
    // `char binds` only while Keybinds is shown (M25-07): the Character
    // page has no action bar; Keybinds asks for it when it opens.
    const steps = [loadGear, keysIfShown, loadMacros, loadHistory, loadCharBnet, keysIfShown];
    for (const load of steps) {
      await load(entry, params, seq);
      if (seq !== character.seq) return;
    }
    character.done = seq;
    // The codex (M25-39) once the pick's runs are done: it reuses their
    // reports, and its own runs never overlap them.
    byId("char-codex-button").hidden = false;
    charNote();
    artPick();
  }

  // Reads the picked character's keys once, when Keybinds is shown.
  async function keysIfShown(entry, params, seq) {
    if (tabShown !== "keybinds" || character.keysAsked === seq) return;
    character.keysAsked = seq;
    await loadKeys(entry, params, seq);
  }

  // Every box a pick draws into, emptied, and what was read for the last one.
  const CHAR_BOXES = [
    "char-header", "char-gear", "char-timeline", "char-profs", "char-keys",
    "char-macros", "char-sources", "char-history",
  ];

  function clearCharacter() {
    for (const id of CHAR_BOXES) byId(id).replaceChildren();
    clearDressing();
    clearDoll3d();
    clearPurist();
    clearSim();
    clearSimc();
    clearAdvise();
    clearCodex();
    clearKeybinds();
    clearSaved();
    clearToday(); // M25-15
    clearTalents();
    clearProfiles();
    character.params = null;
    clearTwink();
    clearTalentTree();
    clearSpells(); // M25-31
    clearCharBnet();
    art.portrait = null;
    byId("char-banner").className = "char-banner";
    byId("char-mark-level").textContent = "";
    character.kept = null;
    byId("char-kept").textContent = "";
    byId("char-kept").hidden = true;
    character.entry = null;
    character.gear = null;
    character.binds = null;
    character.macros = null;
  }

  // The character's name, the page's heading.
  function charTitle(text) {
    const title = make("h2", text);
    title.className = "char-name";
    return title;
  }

  // A refusal or any other error, in the CLI's own words, in `box`.
  function charError(box, reply, command) {
    const text = reply.error ? shown(reply.error) : "wowlab " + command + " printed something this page does not know.";
    const error = make("p", text);
    error.className = "char-error";
    box.replaceChildren(error);
  }

  async function loadGear(entry, params, seq) {
    const reply = await runJson(["char", "gear"], params);
    if (seq !== character.seq) return;
    const report = reply.data;
    if (reply.error || !report || !Array.isArray(report.slots) || !Array.isArray(report.empty_slots)) {
      // A refusal, a record with no gear, or any other error: the CLI's text.
      charError(byId("char-gear"), reply, "char gear");
      return;
    }
    character.gear = report;
    drawCharHeader();
    drawCharSources(report);
    drawGear(report);
    drawDressing(report.dressing);
    drawPurist(report.purist);
    byId("char-sim-button").hidden = false;
    byId("char-simc-button").hidden = false;
    drawSaved(report.saved_links, params);
    drawToday(report.today, params, report.flavor_folder); // M25-15
    drawTalents(report.talents, params);
    drawProfiles(report.links, report.saved_links);
  }

  // One fact; `title`, when given, is the exact value behind the one shown.
  function charFact(list, label, value, title) {
    list.appendChild(make("dt", label));
    const dd = make("dd", value);
    if (typeof title === "string" && title) dd.title = title;
    list.appendChild(dd);
  }

  function numberWords(value) {
    return typeof value === "number" ? String(value) : "not returned";
  }

  // A value the record does not hold, with the record's reason when it
  // gives one, as `char gear` prints it.
  function notRecorded(absent) {
    return typeof absent === "string" && absent ? "not recorded: " + visible(absent) : "not recorded";
  }

  const charObj = (v) => (v && typeof v === "object" ? v : {});

  // The picked character's row of `char list --summary` (the All characters
  // cards' report), for its professions; null until that report is read or
  // when it does not list the character. The flavor counts when both name one.
  function hubRowOf(entry) {
    // A character kept only in a backup carries its own row (M18-06).
    if (entry && entry.kept) return entry.kept;
    if (!entry || !hub.report) return null;
    const flavor = character.flavor || (hubStr(entry.flavor) ? entry.flavor : null);
    for (const row of objects(hub.report.rows)) {
      if (row.account !== entry.account || row.realm_folder !== entry.realm_folder || row.label !== entry.label) continue;
      if (flavor && hubStr(row.flavor) && row.flavor !== flavor) continue;
      return row;
    }
    return null;
  }

  // The flavor the picked character was read in.
  function charFlavor(entry) {
    const gear = character.gear;
    if (gear && hubStr(gear.flavor_folder)) return gear.flavor_folder;
    if (character.flavor) return character.flavor;
    return entry && hubStr(entry.flavor) ? entry.flavor : null;
  }

  // The class, race and level of `char gear`'s report, in the shape of a
  // `char list --summary` row, so the header names them as a card does.
  function identityRow(report) {
    const identity = charObj(report.identity);
    const names = charObj(report.names);
    return {
      level: report.level,
      class_name: names.class_name,
      class_file: identity.class_file,
      class_id: identity.class_id,
      race_name: names.race,
      race_id: identity.race_id,
    };
  }

  // One figure under the name: a big value over its word.
  function charStat(list, word, value) {
    const box = make("div");
    box.className = "char-stat";
    const big = make("dd", value);
    big.className = "char-stat-value";
    const small = make("dt", word);
    small.className = "char-stat-word";
    box.append(small, big);
    list.appendChild(box);
  }

  // The banner's band (M25-03): in the class colour, the name, "Level 29
  // Race Class · game", the item level and when it was last played; the
  // level also in the mark's frame until a picture covers it. Drawn from
  // `char gear` and, once read, the character's card row.
  function drawCharHeader() {
    const entry = character.entry;
    const report = character.gear;
    if (!entry || !report) return;
    const row = identityRow(report);
    const card = hubRowOf(entry);
    const look = classLook(row);
    byId("char-banner").className = look ? "char-banner " + look : "char-banner";
    const level = hubNum(row.level);
    byId("char-mark-level").textContent = level !== null ? String(level) : "";
    const who = make("div");
    who.className = "char-who";
    who.appendChild(charTitle(card ? cardName(card) : visible(entry.label)));
    const flavor = charFlavor(entry);
    const kind = [level !== null ? "Level " + level : null, cardWho(row)].filter((x) => x).join(" ");
    const line = [kind, flavor ? visible(gameWords(flavor)) : null].filter((x) => x).join(" · ");
    if (line) {
      const words = make("p", line);
      words.className = "card-class";
      who.appendChild(words);
    }
    const stats = make("dl");
    stats.className = "char-stats";
    const ilvl = hubNum(charObj(report.average).equipped);
    charStat(stats, "Item level", ilvl !== null ? ilvl.toFixed(1) : "—");
    charStat(stats, "Last played", playedDay(report.mtime_ns) || "—");
    byId("char-header").replaceChildren(who, stats);
    drawProfessions();
  }

  // Where this comes from (M25-07), as the roster's (M25-01): the file the
  // page was read from, with its path and when the game wrote it, then the
  // armory save when there is one, then the record's notes. Nothing the
  // banner already says (level, class, race, item level) is repeated.
  function drawCharSources(report) {
    const box = byId("char-sources");
    const name = visible(character.entry ? character.entry.label : String(report.character));
    const file = String(report.file);
    const flavor = charFlavor(character.entry);
    const kept = Boolean(character.kept);
    const path = flavor && !kept ? flavor + "/" + file : file;
    const place = kept ? "in your backup, path from its game folder" : "path from your game folder";
    const lines = [sourceLine(name, place, path, report.mtime_ns, false)];
    const missing = charMissingLine(report);
    if (missing) lines.push(missing);
    const list = make("ul");
    list.className = "roster-sources";
    list.append(...lines);
    box.replaceChildren(list);
    const notes = texts(report.notes);
    if (notes.length) box.appendChild(charNotes(notes));
  }

  // What the save leaves out, each with the record's reason, in one line:
  // the banner shows only what is there.
  function charMissingLine(report) {
    const identity = charObj(report.identity);
    const average = charObj(report.average);
    const parts = [];
    if (typeof report.level !== "number") parts.push("level: " + notRecorded(report.level_absent));
    if (typeof identity.class_id !== "number") parts.push("class: " + notRecorded(identity.class_id_absent));
    if (typeof identity.race_id !== "number") {
      const same = typeof identity.class_id !== "number" && hubStr(identity.race_id_absent) &&
        identity.race_id_absent === identity.class_id_absent;
      parts.push("race: " + (same ? "as for class" : notRecorded(identity.race_id_absent)));
    }
    if (typeof average.absent === "string") parts.push("item level: " + notRecorded(average.absent));
    if (!parts.length) return null;
    const item = make("li", "Not in this save: " + parts.join("; "));
    item.className = "roster-source";
    return item;
  }

  // The class the server's stylesheet paints an item name with: the colour
  // code with its letters in lower case and ":" written "_", as
  // `gear.colour_class` builds it. A code with no rule keeps the text colour.
  function colourClass(code) {
    if (typeof code !== "string" || !/^[0-9A-Za-z:]{1,16}$/.test(code)) return "";
    return "colour-" + code.toLowerCase().replace(/:/g, "_");
  }

  // The colour code of an item link (`|c<code>|H...`), as `itemlink` reads it.
  function linkColour(link) {
    const found = typeof link === "string" ? /^\|c([0-9A-Za-z:]{1,16})\|H/.exec(link) : null;
    return found ? found[1] : "";
  }

  function slotLabel(entry) {
    return typeof entry.slot_name === "string" && entry.slot_name ? visible(entry.slot_name) : "Slot " + entry.slot;
  }

  function idList(value) {
    const ids = (Array.isArray(value) ? value : []).filter((n) => typeof n === "number");
    return ids.length ? ids.map(String).join(", ") : "none";
  }

  // The gear on a paperdoll, as the character sheet lays it out (M25-06):
  // the left and right columns around the figure, the weapons below, by the
  // client's slot numbers, so the tab order is the sheet's. A slot the
  // report gives that is in none of them goes after the weapons, so nothing
  // is left out. Each slot is a square: the item's icon framed in its
  // quality's colour, the item level in a corner, a tip on hover or focus,
  // the details on a click; an empty slot is its outline. Below 40rem the
  // style sheet stacks it into a list, each tip beside its square.
  const GEAR_COLUMNS = [
    [1, 2, 3, 15, 5, 4, 19, 9],
    [10, 6, 7, 8, 11, 12, 13, 14],
    [16, 17, 18],
  ];
  const DOLL_COLUMNS = ["gear-col doll-left", "gear-col doll-right", "gear-col gear-weapons"];

  function drawGear(report) {
    const body = byId("char-gear");
    body.replaceChildren();
    const itemLinks = gearLinkPool(report.item_links);
    const icons = slotIcons(report.item_icons);
    const bySlot = new Map();
    for (const slot of report.slots) if (slot && typeof slot.slot === "number") bySlot.set(slot.slot, { slot: slot, filled: true });
    for (const slot of report.empty_slots) {
      if (slot && typeof slot.slot === "number" && !bySlot.has(slot.slot)) bySlot.set(slot.slot, { slot: slot, filled: false });
    }
    const placed = new Set(GEAR_COLUMNS.flat());
    const rest = Array.from(bySlot.keys()).filter((n) => !placed.has(n)).sort((a, b) => a - b);
    const doll = make("div");
    doll.className = "doll";
    // Each slot's row, for the twink gap marks (M25-12).
    gaps.rows.clear();
    gaps.marks = [];
    // The one open detail, closed when another opens.
    const open = { shut: null };
    GEAR_COLUMNS.forEach((numbers, at) => {
      const list = make("ul");
      list.className = DOLL_COLUMNS[at];
      const shown = at === GEAR_COLUMNS.length - 1 ? numbers.concat(rest) : numbers;
      for (const n of shown) {
        const row = bySlot.get(n);
        if (!row) continue;
        const item = row.filled ? gearItem(row.slot, itemLinks, icons, open) : emptyItem(row.slot);
        gaps.rows.set(n, item);
        list.appendChild(item);
      }
      if (list.children.length) doll.appendChild(list);
      // The figure: the banner's art, cropped to the middle, or the 3D model.
      if (at === 0) doll.appendChild(dollCentre());
    });
    body.appendChild(doll);
    const bar = dollModelBar();
    if (bar) body.appendChild(bar);
    markGaps();
    if (bar && doll3d.on) dollModelShow(false);
  }

  // ─── the 3D character in the paperdoll's centre (M25-43) ───
  // The centre holds the banner's art (the figure) and a <wowlab-model>.
  // "Show in 3D" reads the model `char model` wrote for the character from
  // GET /api/char-model, whose path the server builds from the folder names
  // (the page never names a file), and, when there is none yet, runs
  // `char model` once (a plain run: it reads the game's files and writes
  // only to wowlab's data folder) and reads it again. "Draw again" runs it
  // again, after a change of gear or look. With the model, one caveat from
  // the facts `char model` wrote beside it (GET /api/char-model-facts): the
  // stand-in look, else the date the gear is as of; the rest is behind
  // Notes. Whatever cannot be shown (no model, a failed run, a browser that
  // cannot draw it) leaves the art, with one sentence why. The choice holds
  // for the page session: a character picked later shows its model when it
  // has one, without a run. What is drawn was decided in Python when the
  // file was written; nothing here holds a game rule.
  const doll3d = {
    on: false, // the player asked for the 3D model this page session
    seq: 0, // the latest read or run; an earlier one shows nothing
    centre: null, // this drawing's centre, its model and its bar
    model: null,
    bar: null,
  };
  const DOLL_SHOWN =
    "Drag to turn it, scroll or pinch to zoom. Draw again after you change gear or look and then log out or /reload.";
  const DOLL_NONE =
    "No 3D model of this character for this game version yet: Show in 3D draws one from the game's files on this computer.";
  const DOLL_DRAWING =
    "Drawing the 3D model from the game's files on this computer. The first time for a game version it downloads the game tables it needs from wago.tools, which takes a while.";
  // The sentence for a run stopped at the page's limit, naming the
  // command for this character (`params`, the run's own) to run instead,
  // each value quoted for a shell as the Addons plans quote theirs.
  function dollTimedOut(params) {
    const line = ["wowlab char model", "--character " + addonsQuote(params.character)];
    if (params.flavor) line.push("--flavor " + addonsQuote(params.flavor));
    line.push("--account " + addonsQuote(params.account));
    return (
      "The page's two-minute limit ended the run before the model was drawn. The game tables already downloaded are kept: Show in 3D again continues, or run " +
      visible(line.join(" ")) + " in a terminal, which has no limit."
    );
  }
  const DOLL_NO_FACTS = "Drawn from the last logout or /reload; not an exact picture of the character in game.";

  // A new character page: nothing in flight lands on it.
  function clearDoll3d() {
    doll3d.seq += 1;
    doll3d.centre = null;
    doll3d.model = null;
    doll3d.bar = null;
  }

  function dollCentre() {
    const centre = make("div");
    centre.className = "doll-centre";
    const model = make("wowlab-model");
    model.className = "doll-model";
    model.hidden = true;
    centre.append(artPage().figure, model);
    doll3d.centre = centre;
    doll3d.model = model;
    return centre;
  }

  // The character whose paperdoll is shown, by its folder names, or null.
  function dollWho() {
    const e = character.entry;
    if (!e || e.kept || !hubStr(e.account) || !hubStr(e.realm_folder) || !hubStr(e.label)) return null;
    return { account: e.account, realm: e.realm_folder, name: e.label, flavor: charFlavor(e) || "" };
  }

  // The bar under the paperdoll, when `char model` is offered and a
  // character is picked: its buttons, its one sentence, the model's one
  // caveat and its notes.
  function dollModelBar() {
    doll3d.bar = null;
    const command = offeredCommands.find((c) => c && samePath(c.path, ["char", "model"]));
    if (!command || command.excluded || !dollWho()) return null;
    const bar = make("div");
    bar.className = "doll-3d";
    const show = make("button", "Show in 3D");
    show.className = "doll-3d-show";
    show.addEventListener("click", () => dollModelShow(true));
    const again = make("button", "Draw again");
    again.className = "doll-3d-again";
    again.hidden = true;
    again.addEventListener("click", () => dollModelDraw());
    const art2d = make("button", "Show the art");
    art2d.className = "doll-3d-art";
    art2d.hidden = true;
    art2d.addEventListener("click", () => dollModelOff());
    const note = make("p");
    note.className = "doll-3d-note";
    const caveat = make("p");
    caveat.className = "doll-3d-caveat";
    caveat.hidden = true;
    const notes = make("details");
    notes.className = "doll-3d-notes";
    notes.hidden = true;
    bar.append(show, again, art2d, note, caveat, notes);
    doll3d.bar = { box: bar, show: show, again: again, art: art2d, note: note, caveat: caveat, notes: notes };
    return bar;
  }

  // The bar's buttons for one state: "off" (Show in 3D), "busy" (none
  // pressable) or "shown" (Draw again and Show the art).
  function dollModelState(state, words, isAlert) {
    const bar = doll3d.bar;
    if (!bar) return;
    bar.show.hidden = state === "shown";
    bar.again.hidden = state !== "shown";
    bar.art.hidden = state !== "shown";
    for (const b of [bar.show, bar.again, bar.art]) b.disabled = state === "busy";
    if (state !== "shown") dollModelFacts(null);
    if (words) announce(bar.note, words, Boolean(isAlert));
    else bar.note.textContent = "";
  }

  // The model's one caveat and its notes, from its facts (`char model`'s
  // CharModelFacts), or the fixed caveat when there are none (`undefined`);
  // `null` hides both.
  function dollModelFacts(facts) {
    const bar = doll3d.bar;
    if (!bar) return;
    bar.caveat.hidden = facts === null;
    bar.notes.hidden = facts === null;
    bar.notes.replaceChildren();
    if (facts === null) {
      bar.caveat.textContent = "";
      return;
    }
    const f = facts && typeof facts === "object" ? facts : {};
    const said = (v) => (typeof v === "string" && v ? visible(v) : null);
    let caveat = said(f.stand_in);
    if (!caveat && f.gear_drawn === true && typeof f.gear_saved_ns === "number") {
      caveat = "Gear as of the last logout or /reload (" + localTime(f.gear_saved_ns) + ").";
    } else if (!caveat && f.gear_drawn === false && said(f.gear_why)) {
      caveat = "No gear drawn: " + said(f.gear_why) + ".";
    }
    bar.caveat.textContent = caveat || DOLL_NO_FACTS;
    const lines = [said(f.likeness), said(f.rest_pose), said(f.sheathed)].filter((t) => t);
    if (!lines.length) {
      bar.notes.hidden = true;
      return;
    }
    bar.notes.append(make("summary", "Notes"), ...lines.map((t) => make("p", t)));
  }

  // The art again, with the sentence why, if any.
  function dollModelBack(words, isAlert) {
    if (doll3d.centre) doll3d.centre.classList.remove("doll-3d-on");
    if (doll3d.model) doll3d.model.hidden = true;
    dollModelState("off", words, isAlert);
  }

  function dollModelOff() {
    doll3d.on = false;
    doll3d.seq += 1;
    if (doll3d.model && typeof doll3d.model.clear === "function") doll3d.model.clear();
    dollModelBack("");
  }

  function dollQuery(w) {
    const query = new URLSearchParams({ account: w.account, realm: w.realm, character: w.name });
    if (w.flavor) query.set("flavor", w.flavor);
    return "?" + query.toString();
  }

  // GET /api/char-model for `w`: { status, bytes }; status 0 when the
  // request did not complete.
  async function dollModelRead(w) {
    try {
      const reply = await fetch(api("/api/char-model") + dollQuery(w), { cache: "no-store", credentials: "omit", headers: keyed() });
      if (!reply.ok) return { status: reply.status, bytes: null };
      return { status: reply.status, bytes: await reply.arrayBuffer() };
    } catch (_) {
      return { status: 0, bytes: null };
    }
  }

  // GET /api/char-model-facts for `w`: the facts object, or undefined.
  async function dollFactsRead(w) {
    try {
      const reply = await fetch(api("/api/char-model-facts") + dollQuery(w), { cache: "no-store", credentials: "omit", headers: keyed() });
      if (!reply.ok) return undefined;
      const facts = await reply.json();
      return facts && typeof facts === "object" ? facts : undefined;
    } catch (_) {
      return undefined;
    }
  }

  // One `char model` run for `w`: null, or the sentence why it failed.
  async function dollModelRun(w) {
    const params = { character: w.realm + "/" + w.name, account: w.account };
    if (w.flavor) params.flavor = w.flavor;
    const ran = await runJson(["char", "model"], params, false, true);
    if (ran.timedOut) return dollTimedOut(params);
    return ran.error ? ran.error : null;
  }

  // Why a read of the model came back without one, or null for "none yet".
  function dollReadWords(got) {
    if (got.status === 404) return null;
    if (got.status === 403) return NO_SESSION;
    return "The 3D model could not be read from wowlab.";
  }

  // Shows `w`'s model from the server, or the art with the sentence why.
  // With `draw`, a character with no model yet gets one `char model` run.
  async function dollModelShow(draw) {
    const w = dollWho();
    if (!w || !doll3d.bar) return;
    doll3d.on = true;
    const seq = ++doll3d.seq;
    dollModelState("busy", "Reading the 3D model…");
    let got = await dollModelRead(w);
    if (seq !== doll3d.seq) return;
    if (got.status === 404 && draw) {
      dollModelState("busy", DOLL_DRAWING);
      const failed = await dollModelRun(w);
      if (seq !== doll3d.seq) return;
      if (failed) return dollModelBack(failed, true);
      got = await dollModelRead(w);
      if (seq !== doll3d.seq) return;
    }
    if (!got.bytes) {
      const why = dollReadWords(got);
      return why ? dollModelBack(why, true) : dollModelBack(DOLL_NONE);
    }
    await dollModelDrawn(w, got.bytes, seq);
  }

  // "Draw again": one `char model` run, then the model it wrote.
  async function dollModelDraw() {
    const w = dollWho();
    if (!w || !doll3d.bar) return;
    const seq = ++doll3d.seq;
    dollModelState("busy", DOLL_DRAWING);
    const failed = await dollModelRun(w);
    if (seq !== doll3d.seq) return;
    if (failed) return dollModelBack(failed, true);
    const got = await dollModelRead(w);
    if (seq !== doll3d.seq) return;
    if (!got.bytes) return dollModelBack(dollReadWords(got) || DOLL_NONE, true);
    await dollModelDrawn(w, got.bytes, seq);
  }

  // The model in the centre, over the art, with its caveat; the art again
  // when the element cannot draw it, with the sentence the element gave.
  async function dollModelDrawn(w, bytes, seq) {
    const model = doll3d.model;
    if (!model || typeof model.show !== "function") return dollModelBack("This browser cannot draw 3D here.", true);
    model.hidden = false;
    doll3d.centre.classList.add("doll-3d-on");
    const drawn = await model.show(bytes);
    if (seq !== doll3d.seq) return;
    if (!drawn) return dollModelBack(model.textContent || "The 3D model could not be shown.", true);
    const facts = await dollFactsRead(w);
    if (seq !== doll3d.seq) return;
    dollModelState("shown", DOLL_SHOWN);
    dollModelFacts(facts);
  }

  // The slot's label, with the quality in words so it does not rest on colour.
  function gearSlotLine(slot) {
    const quality = typeof slot.quality === "string" && slot.quality ? " · " + visible(slot.quality) : "";
    const line = make("span", slotLabel(slot) + quality);
    line.className = "gear-slot";
    return line;
  }

  // A slot's square, holding its picture's box (empty for an empty slot).
  function gearTile(tag, value) {
    const tile = make(tag);
    tile.className = tag === "button" ? "gear-more gear-tile" : "gear-tile gear-tile-empty";
    tile.appendChild(picture(value, "icon"));
    return tile;
  }

  // What a slot's tip says; in the list, beside its square.
  function gearTip(lines) {
    const tip = make("div");
    tip.className = "gear-tip";
    tip.append(...lines);
    return tip;
  }

  function emptyItem(slot) {
    const li = make("li");
    li.className = "gear-row gear-row-empty";
    const empty = make("span", "Empty");
    empty.className = "gear-empty";
    // A stop for the keyboard in the sheet's order, named for a screen
    // reader; focus shows its tip.
    const tile = gearTile("span", null);
    tile.tabIndex = 0;
    tile.setAttribute("role", "img");
    tile.setAttribute("aria-label", slotLabel(slot) + ", empty");
    li.append(tile, gearTip([gearSlotLine(slot), empty]));
    tipKeys(li, null);
    return li;
  }

  // Escape on a row: `close` its open detail (true when it did), else hide
  // the tip until the pointer or focus leaves the row.
  function tipKeys(li, close) {
    li.addEventListener("keydown", (ev) => {
      if (!ev || ev.key !== "Escape") return;
      if (!close || !close()) li.classList.add("tip-off");
    });
    for (const ev of ["mouseleave", "focusout"]) li.addEventListener(ev, () => li.classList.remove("tip-off"));
  }

  // A filled slot: its square is the button that opens its detail, drawn
  // hidden; the detail leads with the item's name, its Wowhead link when
  // there is one (M21-04), else plain text (`itemLinks` is drawGear's
  // `gearLinkPool`). Escape closes the detail, else hides the tip.
  function gearItem(slot, itemLinks, icons, open) {
    const li = make("li");
    li.className = "gear-row";
    const shownName = visible(String(slot.name));
    const colour = colourClass(slot.colour);
    const tile = gearTile("button", icons.get(slot.slot));
    tile.type = "button";
    if (colour) tile.classList.add("item-name", colour);
    tile.setAttribute("aria-expanded", "false");
    const level = typeof slot.item_level === "number" ? ", item level " + slot.item_level : "";
    tile.setAttribute("aria-label", slotLabel(slot) + ": " + shownName + level + ", details");
    const lines = [gearSlotLine(slot), make("span", shownName)];
    lines[1].className = colour ? "item-name " + colour : "item-name";
    if (typeof slot.item_level === "number") {
      const level = make("span");
      level.className = "gear-level";
      level.append(unseen("item level "), make("span", String(slot.item_level)));
      tile.appendChild(level);
      lines.push(make("span", "Item level " + slot.item_level));
    }
    lines.push(make("span", typeof slot.enchant_id === "number" ? "Enchant id " + slot.enchant_id : "No enchant"));
    if (idList(slot.gem_ids) !== "none") lines.push(make("span", "Gem ids " + idList(slot.gem_ids)));
    const linked = itemLinks.take(slot);
    const name = linked.anchor || make("span");
    name.textContent = shownName;
    name.className = linked.anchor ? "gear-name gear-wowhead" : "gear-name";
    if (colour) name.classList.add(colour);
    name.title = typeof slot.quality === "string" && slot.quality ? visible(slot.quality) : "";
    const detail = gearDetail(slot, linked.why, name);
    const set = (shown) => {
      detail.hidden = !shown;
      tile.setAttribute("aria-expanded", shown ? "true" : "false");
      if (!shown && open.shut === close) open.shut = null;
    };
    const close = () => set(false);
    tile.addEventListener("click", () => {
      const opening = detail.hidden;
      if (open.shut) open.shut();
      set(opening);
      if (opening) open.shut = close;
    });
    tipKeys(li, () => {
      if (detail.hidden) return false;
      close();
      tile.focus();
      return true;
    });
    li.append(tile, gearTip(lines), detail);
    return li;
  }

  // ─── the gear rows' Wowhead links (M21-04) ───
  // `char gear --json`'s `item_links`: each filled slot's Wowhead page, by
  // slot number. Each is drawn in one of page.html's static links (the page
  // makes no link of its own), handed out in the order the rows are drawn,
  // and only for an address `outsideAddress` passes for Wowhead; else the
  // name stays plain text and the row's detail says why.
  const GEAR_LINK_COUNT = 20;
  const gearLinks = [];
  for (let at = 0; at < GEAR_LINK_COUNT; at += 1) gearLinks.push(byId("char-gear-wowhead-" + at));

  function gearLinkPool(given) {
    const bySlot = new Map();
    for (const row of Array.isArray(given) ? given : []) {
      if (row && typeof row === "object" && typeof row.slot === "number" && row.link && typeof row.link === "object") {
        if (!bySlot.has(row.slot)) bySlot.set(row.slot, row.link);
      }
    }
    for (const anchor of gearLinks) {
      if (!anchor) continue;
      hideOutside(anchor);
      anchor.textContent = "";
    }
    let next = 0;
    return {
      // `{anchor, why}`: a static link pointed at the slot's page, or null
      // and why not (null when the report says nothing of this slot).
      take(slot) {
        const link = bySlot.get(slot.slot);
        if (!link) return { anchor: null, why: null };
        if (typeof link.url !== "string") {
          return { anchor: null, why: typeof link.why === "string" && link.why ? link.why : "no reason given" };
        }
        const anchor = next < gearLinks.length ? gearLinks[next] : null;
        if (!anchor) return { anchor: null, why: "this page draws at most " + GEAR_LINK_COUNT + " item links" };
        if (!pointOutside(anchor, link.url, "wowhead")) return { anchor: null, why: NOT_LINKED };
        next += 1;
        return { anchor: anchor, why: null };
      },
    };
  }

  function gearDetail(slot, noLink, name) {
    const box = make("div");
    box.className = "gear-detail";
    box.hidden = true;
    box.appendChild(name);
    const list = make("dl");
    charFact(list, "Item level", numberWords(slot.item_level));
    charFact(list, "Item id", typeof slot.item_id === "number" ? String(slot.item_id) : "not in the link");
    const code = visible(String(slot.colour));
    charFact(
      list,
      "Quality",
      typeof slot.quality === "string" && slot.quality
        ? visible(slot.quality) + " (colour code " + code + ")"
        : "colour code " + code + " is not in the slot table",
    );
    charFact(list, "Enchant", typeof slot.enchant_id === "number" ? String(slot.enchant_id) : "none");
    charFact(list, "Gems", idList(slot.gem_ids));
    charFact(list, "Bonus ids", idList(slot.bonus_ids));
    if (slot.crafter_removed === true) charFact(list, "Crafter", "the crafter's GUID was removed from this link");
    if (typeof noLink === "string" && noLink) charFact(list, "Wowhead", "no link: " + visible(noLink));
    list.appendChild(make("dt", "Link"));
    const link = make("dd");
    const raw = make("code", visible(String(slot.raw_link)));
    raw.className = "gear-link";
    link.append(raw, copyButton(String(slot.raw_link), "Copy this item link"));
    list.appendChild(link);
    box.appendChild(list);
    return box;
  }

  // ─── the professions (M18-05): the card row's, as chips (M25-07) ───

  function drawProfessions() {
    const box = byId("char-profs");
    const entry = character.entry;
    if (!entry || !character.gear) return;
    const row = hubRowOf(entry);
    box.replaceChildren();
    if (!row) {
      box.appendChild(charLine(hub.report ? "Not listed under All characters." : "Reading…", "char-none"));
      return;
    }
    const list = Array.isArray(row.professions) ? objects(row.professions) : null;
    if (list === null) {
      box.appendChild(charLine("Not recorded for this character.", "char-none"));
      return;
    }
    if (!list.length) {
      box.appendChild(charLine("No professions yet.", "char-none"));
      return;
    }
    const chips = make("div");
    chips.className = "char-profs";
    for (const p of list) chips.appendChild(cardProfession(p));
    box.appendChild(chips);
  }

  // ─── outside links (M21-03) ───
  // The allowlist the server sent: each site key with its origin, kept only
  // when the key is a plain word and the origin is an https: origin exactly
  // as the URL parser writes it (no path, no port, no user name).
  function takeLinkOrigins(given) {
    linkOrigins.clear();
    if (!given || typeof given !== "object" || Array.isArray(given)) return;
    for (const site of Object.keys(given)) {
      const origin = given[site];
      if (!/^[a-z][a-z0-9_]{0,31}$/.test(site) || typeof origin !== "string") continue;
      let parsed = null;
      try {
        parsed = new URL(origin);
      } catch (_) {
        continue;
      }
      if (parsed.protocol !== "https:" || parsed.origin !== origin) continue;
      if (parsed.username !== "" || parsed.password !== "") continue;
      linkOrigins.set(site, origin);
    }
  }

  // The one check every outside link goes through: the address, when it
  // parses, is https:, its origin is exactly the origin the allowlist gives
  // the site it names, it has no user name or password, and the parser
  // writes it back unchanged; else null, and the caller draws no link.
  function outsideAddress(value, site) {
    if (typeof value !== "string" || typeof site !== "string") return null;
    const origin = linkOrigins.get(site);
    if (typeof origin !== "string") return null;
    let parsed = null;
    try {
      parsed = new URL(value);
    } catch (_) {
      return null;
    }
    if (parsed.protocol !== "https:" || parsed.origin !== origin) return null;
    if (parsed.username !== "" || parsed.password !== "" || parsed.toString() !== value) return null;
    return value;
  }

  // The page's one URL sink: a static link of page.html (each opens in a new
  // tab, `rel="noopener noreferrer"`) given an address `outsideAddress`
  // returned.
  function pointLink(link, checked) {
    link.href = checked;
  }

  // ─── pictures (M22-10; ADR-0040 (1)) ───
  // Item icons from Wowhead's icon CDN and portraits from the armory's
  // render host: the two picture origins the server sends with the command
  // list (`image_origins`; the CSP's `img-src` names them and nothing else).
  // An address is one the CLI built and checked, from the game tables or a
  // saved armory profile; the page checks it again and draws a picture
  // only for an address `imageAddress` passes for its kind. Every picture
  // sits in a box of fixed size, drawn whether or not the picture loads (no
  // network, a refused address, an item with no icon), so a broken picture
  // never moves the row; a picture that fails to load is hidden in its box.
  const imageOrigins = new Map();
  const IMAGE_KINDS = ["icon", "portrait"];

  function takeImageOrigins(given) {
    imageOrigins.clear();
    if (!given || typeof given !== "object" || Array.isArray(given)) return;
    for (const kind of IMAGE_KINDS) {
      const origin = given[kind];
      if (typeof origin !== "string") continue;
      let parsed = null;
      try {
        parsed = new URL(origin);
      } catch (_) {
        continue;
      }
      if (parsed.protocol !== "https:" || parsed.origin !== origin) continue;
      if (parsed.username !== "" || parsed.password !== "") continue;
      imageOrigins.set(kind, origin);
    }
  }

  // The one check every picture goes through: the address parses, is
  // https:, its origin is exactly the one listed for its kind, it has no
  // user name, password, query or fragment, and the parser writes it back
  // unchanged; else null, and the box stays empty.
  function imageAddress(value, kind) {
    if (typeof value !== "string" || typeof kind !== "string") return null;
    const origin = imageOrigins.get(kind);
    if (typeof origin !== "string") return null;
    let parsed = null;
    try {
      parsed = new URL(value);
    } catch (_) {
      return null;
    }
    if (parsed.protocol !== "https:" || parsed.origin !== origin) return null;
    if (parsed.username !== "" || parsed.password !== "") return null;
    if (parsed.search !== "" || parsed.hash !== "" || parsed.toString() !== value) return null;
    // An empty `?` or `#` parses to "" and writes back as it was: refused here.
    if (value.includes("?") || value.includes("#")) return null;
    return value;
  }

  // The page's one picture sink, given an address `imageAddress` returned.
  function pointImage(img, checked) {
    img.src = checked;
  }

  // One picture of `kind` when `value` passes `imageAddress`, else null.
  // The picture is decorative (empty alt): the text beside it names what it
  // shows. One that fails to load is hidden.
  function checkedImage(value, kind) {
    const checked = imageAddress(value, kind);
    if (checked === null) return null;
    const img = make("img");
    img.alt = "";
    img.decoding = "async";
    img.loading = "lazy";
    img.referrerPolicy = "no-referrer";
    img.addEventListener("error", () => {
      img.hidden = true;
    });
    pointImage(img, checked);
    return img;
  }

  // A fixed-size box for one picture of `kind`, holding it when there is one.
  function picture(value, kind) {
    const box = make("span");
    box.className = kind === "portrait" ? "pic pic-portrait" : "pic";
    const img = checkedImage(value, kind);
    if (img) box.appendChild(img);
    return box;
  }

  // `node` led by its picture's box, the two kept together on one line.
  function withPicture(value, kind, node) {
    const lead = make("div");
    lead.className = "pic-lead";
    lead.append(picture(value, kind), node);
    return lead;
  }

  // `char gear --json`'s `item_icons`, by slot number.
  function slotIcons(given) {
    const bySlot = new Map();
    for (const row of Array.isArray(given) ? given : []) {
      if (row && typeof row === "object" && typeof row.slot === "number" && typeof row.url === "string" && !bySlot.has(row.slot)) {
        bySlot.set(row.slot, row.url);
      }
    }
    return bySlot;
  }

  // ─── art (M23-11; ADR-0041) ───
  // `art show --json` says which picture each slot of a character shows.
  // One `art show --all` covers the cards; the character page reads its
  // own character when the list did not hold it. A picture comes only from
  // the server's own `/api/art/<sha256>.<ext>`, built here from a checked
  // hash and kind, never from an address a reply gives. Until a picture
  // is ready its box shows the side's gradient, the same size either way.
  // `art fill` runs only for the character whose page is shown, once a
  // page session, when a slot is still on its gradient and art is not off:
  // never at the start, on a timer or for a character not on screen. It
  // also runs as `art fill --choices`, once per click on "Choose art" or
  // its "More" (M23-17), never while another runs.
  const ART_EXT = { png: "png", jpeg: "jpg", webp: "webp" };
  const ART_SIDES = ["alliance", "horde", "neutral"];
  // The banner's one mark (M25-03): a saved portrait, else the crest, else
  // the class icon; until one is ready its frame shows the level.
  const ART_MARK = ["crest", "class_icon"];
  const PORTRAIT_KEYS = ["avatar", "inset", "main-raw"];
  const art = {
    asked: null, // the one `art show --all`
    chars: [], // each character's art: {account, character, flavor, level, faction, slots}
    none: new Set(), // characters whose `art show` failed: their gradients
    tried: new Set(), // characters the page read on their own
    filled: new Set(), // characters `art fill` ran for this page session
    filling: false, // one fill at a time; artPaint after it looks again
    cards: [], // [row, class box, race box, spec box] of every card drawn
    boxes: null, // the banner's `hero` (the art) and `mark`, and the paperdoll's `figure`
    portrait: null, // the picked character's saved portrait address, or null
    markFor: null, // the banner mark's picture and slot, for the codex (M25-39)
    pics: new WeakMap(), // a box: its picture and that picture's address
    ground: "", // the background's address, "" for the gradient
    groundSeq: 0,
    pages: {}, // a slot: its last SteamGridDB browse, `{page, more, left}`
  };
  const artKey = (account, name, flavor) => [flavor || "", account, name].join("\u0000");

  // The server's address for one stored picture, or null: a hash of 64
  // lower-case hex digits and a kind the store records, and, when the
  // reply gives an address too, that same address.
  function artAddress(c) {
    if (!c || typeof c !== "object" || c.state !== "ready") return null;
    const sha = c.sha256;
    if (typeof sha !== "string" || !/^[0-9a-f]{64}$/.test(sha)) return null;
    if (typeof c.kind !== "string" || !Object.prototype.hasOwnProperty.call(ART_EXT, c.kind)) return null;
    const address = "/api/art/" + sha + "." + ART_EXT[c.kind];
    if (c.url !== undefined && c.url !== null && c.url !== address) return null;
    return address;
  }

  // The page's one art sink, given an address `artAddress` built.
  function pointArt(img, address) {
    img.src = address;
  }

  // The site buttons' icons (M25-05): the server's own `/site-icon/` path
  // of each site `site_icons` names, in that site's static `img`; a site
  // with none keeps its glyph.
  function drawSiteIcons(given) {
    for (const [site, path] of Object.entries(charObj(given))) {
      const img = /^[a-z]{1,32}$/.test(site) ? byId("icon-" + site) : null;
      if (!img || !["png", "ico"].some((e) => path === "/site-icon/" + site + "." + e)) continue;
      img.addEventListener("error", () => { img.hidden = true; });
      img.src = path;
      img.hidden = false;
    }
  }

  // The character `art` holds for this account, character folder and
  // flavor; null when its read failed; undefined when not read.
  function artOf(account, name, flavor) {
    const found = art.chars.find((c) => c.account === account && c.character === name &&
      (!flavor || !c.flavor || c.flavor === flavor));
    if (found) return found;
    return art.none.has(artKey(account, name, flavor)) ? null : undefined;
  }

  // Takes an ArtShowReport (or an ArtFillReport's `character`): what does
  // not have the shape adds nothing.
  function artTake(report) {
    if (!report || typeof report !== "object" || !Array.isArray(report.characters)) return false;
    const level = ["full", "install", "off"].includes(report.level) ? report.level : "off";
    const flavor = hubStr(report.flavor_folder) || "";
    for (const c of objects(report.characters)) {
      if (typeof c.account !== "string" || typeof c.character !== "string") continue;
      const slots = new Map();
      // Each slot's own picture from the game folder, ready, whatever is
      // chosen (a pin may stand before it): the spec rule compares it too.
      const own = new Map();
      for (const s of objects(c.slots)) {
        if (typeof s.slot !== "string") continue;
        if (s.chosen && typeof s.chosen === "object") slots.set(s.slot, s.chosen);
        const found = objects(s.candidates).find((k) => k.source === "install" && k.state === "ready");
        if (found) own.set(s.slot, found);
      }
      const facts = c.facts && typeof c.facts === "object" ? c.facts : {};
      const row = { account: c.account, character: c.character, flavor: flavor, level: level, slots: slots,
        own: own, faction: ART_SIDES.includes(facts.faction) ? facts.faction : null, classFile: hubStr(facts.class_file) };
      art.chars = art.chars.filter((o) => !(o.account === row.account && o.character === row.character &&
        o.flavor === row.flavor));
      art.chars.push(row);
      art.none.delete(artKey(row.account, row.character, flavor));
    }
    return true;
  }

  function artOffered() {
    return offeredCommands.some((c) => c && samePath(c.path, ["art", "show"]) && !c.excluded);
  }

  // `box` shows `c`'s picture, or, when it has none, its gradient. A
  // picture that does not load is hidden; the box keeps its size.
  function artInto(box, c) {
    const address = artAddress(c);
    const had = art.pics.get(box);
    if (had && had.address === address) return;
    if (had) had.img.remove();
    art.pics.delete(box);
    if (!address) return;
    const img = make("img");
    img.alt = "";
    img.decoding = "async";
    img.addEventListener("error", () => {
      img.hidden = true;
    });
    pointArt(img, address);
    box.prepend(img);
    art.pics.set(box, { img: img, address: address });
  }

  function artBox(className) {
    const box = make("span");
    box.className = className;
    return box;
  }

  // Whether the spec's picture is the class's own file: the same stored
  // image (its content hash), never a name, as the class shows it or as the
  // game folder gives it (a pinned class icon does not bring the game's
  // back as the spec). A game whose spec rows carry the class icon (one
  // spec per class) would show it twice (M25-01).
  function artSpecIsClass(c) {
    if (!c) return false;
    const spec = artAddress(c.slots.get("spec_icon"));
    if (spec === null) return false;
    const own = c.own ? c.own.get("class_icon") : null;
    return spec === artAddress(c.slots.get("class_icon")) || spec === artAddress(own);
  }

  // A card's class, race and spec icons, one per meaning, in their tiles
  // at the end of its foot (never beside the name), drawn with the card.
  // The spec tile is left out when it is the class icon's file.
  function artTiles(foot, row) {
    const tiles = [artBox("art-icon"), artBox("art-icon"), artBox("art-icon")];
    const box = artBox("card-art");
    box.append(...tiles);
    foot.appendChild(box);
    art.cards.push([row, ...tiles]);
    artCard(row, ...tiles);
  }

  function artCard(row, cls, race, spec) {
    const c = artOf(row.account, row.realm_folder + "/" + row.label, hubStr(row.flavor));
    const slots = c ? c.slots : new Map();
    artInto(cls, slots.get("class_icon"));
    artInto(race, slots.get("race_icon"));
    artInto(spec, slots.get("spec_icon"));
    spec.hidden = artSpecIsClass(c);
  }

  // The character on the page: picked from the game folder, not a backup.
  function artPicked() {
    const e = character.entry;
    if (!e || e.kept) return null;
    return { account: e.account, character: e.realm_folder + "/" + e.label, flavor: charFlavor(e) || "" };
  }

  // The character the page wears: the one picked, else the latest played.
  function artCurrent() {
    if (character.entry) return artPicked();
    const rows = homeView.report ? cardOrder(objects(homeView.report.rows)) : [];
    const row = rows.find((r) => recorded(r));
    return row ? { account: row.account, character: row.realm_folder + "/" + row.label, flavor: hubStr(row.flavor) || "" } : null;
  }

  // The background: the next picture decoded in the hidden layer, then the
  // two swapped (a crossfade; the style sheet makes it instant under
  // reduced motion). A picture that cannot be decoded leaves the last.
  async function artGround(c) {
    const layer = document.querySelector(".art-ground");
    const address = artAddress(c) || "";
    if (!layer || address === art.ground) return;
    art.ground = address;
    const seq = ++art.groundSeq;
    const [a, b] = Array.from(layer.querySelectorAll("img"));
    if (!a || !b) return;
    const shown = a.classList.contains("on") ? a : b.classList.contains("on") ? b : null;
    if (!address) {
      a.classList.remove("on");
      b.classList.remove("on");
      return;
    }
    const next = shown === a ? b : a;
    pointArt(next, address);
    try {
      await next.decode();
    } catch (_) {
      if (seq === art.groundSeq) art.ground = "";
      return;
    }
    if (seq !== art.groundSeq) return;
    next.classList.add("on");
    if (shown) shown.classList.remove("on");
  }

  // Draws what is known: the side on <html>, the background, the cards
  // and the character page; then asks for a fill if one is due.
  function artPaint() {
    const cur = artCurrent();
    const c = cur ? artOf(cur.account, cur.character, cur.flavor) : null;
    if (!cur || c !== undefined) {
      const root = document.documentElement;
      if (c && c.faction) root.dataset.faction = c.faction;
      else delete root.dataset.faction;
      artGround(c ? c.slots.get("background") : null);
    }
    for (const [row, cls, race, spec] of art.cards) artCard(row, cls, race, spec);
    const picked = artPicked();
    const shown = picked ? artOf(picked.account, picked.character, picked.flavor) : null;
    const boxes = artPage();
    const slots = shown ? shown.slots : new Map();
    // The first slot the player pinned a stored picture for, else the first
    // with a stored picture, else the last slot's gradient.
    const has = (s) => artAddress(slots.get(s)) !== null;
    const ready = (names) => names.find((s) => has(s) && slots.get(s).source === "pin") ||
      names.find(has) || names[names.length - 1];
    const hero = slots.get(ready(["hero", "background"]));
    artInto(boxes.hero, hero);
    artInto(boxes.figure, hero);
    const mark = ready(ART_MARK);
    // The codex (M25-39) draws the same mark through `artMark` again.
    art.markFor = { c: slots.get(mark), slot: mark };
    artMark(boxes.mark, art.markFor.c, mark);
    const w = artWho();
    byId("art-open").hidden = !w || !artOffered();
    if (!w || w.k != art.pickFor) byId("art-pick").hidden = true;
    artFill();
  }

  // The character page's banner (M25-03): the hero art, else the
  // background, full width, and one framed mark on the band by the name.
  // The paperdoll's figure (M25-06) shows the same art, cropped.
  function artPage() {
    if (!art.boxes) art.boxes = { hero: byId("char-art"), mark: byId("char-mark"), figure: artBox("art-hero doll-figure") };
    return art.boxes;
  }

  // The mark: the saved portrait when its address passes `imageAddress`,
  // else `c`'s stored picture (the crest or class icon, `slot`) through
  // `artInto`; with neither, the frame's level shows.
  function artMark(box, c, slot) {
    const portrait = imageAddress(art.portrait, "portrait");
    box.className = "art-mark card-level mark-" + (portrait ? "portrait" : slot === "crest" ? "crest" : "icon");
    if (!portrait) return artInto(box, c);
    const had = art.pics.get(box);
    if (had && had.address === portrait) return;
    if (had) had.img.remove();
    const img = checkedImage(portrait, "portrait");
    box.prepend(img);
    art.pics.set(box, { img: img, address: portrait });
  }

  // The picked character's saved armory profile (`blizzard show` or
  // `fetch`), or null: the first of `PORTRAIT_KEYS` it holds whose address
  // passes `imageAddress` goes in the mark.
  function artPortrait(profile) {
    const assets = profile && typeof profile === "object" ? objects(profile.portrait) : [];
    const ok = (key) => assets.find((a) => a.key === key && imageAddress(a.url, "portrait") !== null);
    const found = PORTRAIT_KEYS.map(ok).find((a) => a);
    art.portrait = found ? found.url : null;
    artPaint();
  }

  // The cards' art, read once a page session: one `art show --all` for
  // each game folder a card is in, one after the other.
  function artLoadAll() {
    if (art.asked || !artOffered()) return;
    art.asked = (async () => {
      await (patchDay.reading || Promise.resolve());
      const rows = homeView.report ? objects(homeView.report.rows).filter(recorded) : [];
      for (const flavor of new Set(rows.map((r) => hubStr(r.flavor) || ""))) {
        const params = flavor ? { all_characters: true, flavor: flavor } : { all_characters: true };
        artTake((await runJson(["art", "show"], params, true, true)).data);
        artPaint();
      }
    })();
  }

  // One character's art, when the cards' reads did not hold it.
  async function artReadOne(who) {
    const params = { character: who.character, account: who.account };
    if (who.flavor) params.flavor = who.flavor;
    const reply = await runJson(["art", "show"], params, true, true);
    if (!artTake(reply.data) && artOf(who.account, who.character, who.flavor) === undefined) {
      art.none.add(artKey(who.account, who.character, who.flavor));
    }
  }

  // The character page's art, once its reads are done.
  async function artPick() {
    if (!artOffered()) return;
    await art.asked;
    const who = artPicked();
    if (!who) return artPaint();
    const key = artKey(who.account, who.character, who.flavor);
    if (artOf(who.account, who.character, who.flavor) === undefined && !art.tried.has(key)) {
      art.tried.add(key);
      await artReadOne(who);
    }
    artPaint();
  }

  // ADR-0041 (2)'s trigger: the character whose page is shown, art not
  // off, a slot still on its gradient, and no fill yet for it this page
  // session (a failing download is not asked again on every view). One
  // fill at a time; its report holds the character's art after.
  async function artFill() {
    if (art.filling) return;
    const who = tabShown === "character" ? artPicked() : null;
    const c = who ? artOf(who.account, who.character, who.flavor) : null;
    if (!c || c.level === "off" || !artOffered()) return;
    // The logo is shown nowhere (M25-03): a logo alone on its gradient asks no fill.
    if (![...c.slots].some(([slot, s]) => slot !== "logo" && s.source === "gradient")) return;
    const key = artKey(c.account, c.character, c.flavor);
    if (art.filled.has(key)) return;
    art.filled.add(key);
    const params = { character: c.character, account: c.account };
    if (c.flavor) params.flavor = c.flavor;
    await artFillFor(params);
  }

  // One `art fill` for one character; its report holds the art after.
  async function artFillFor(params) {
    art.filling = true;
    try {
      const done = (await runJson(["art", "fill"], params, true, true)).data;
      if (done && done.character) {
        artTake({ level: done.level, flavor_folder: done.flavor_folder, characters: [done.character] });
      }
    } finally {
      art.filling = false;
    }
    artPaint();
  }

  // ─── choose art (M23-12; ADR-0041 (2, 5)) ───
  // Nothing runs before the click (ADR-0041 (2)).
  function artWho() {
    const w = artPicked();
    if (w) {
      w.p = { character: w.character, account: w.account };
      if (w.flavor) w.p.flavor = w.flavor;
      w.c = artOf(w.account, w.character, w.flavor) || {};
      w.k = artKey(w.account, w.character, w.flavor);
    }
    return w;
  }

  async function artChoose() {
    const w = artWho();
    if (!w || !artOffered()) return;
    art.pickFor = w.k;
    byId("art-pick").hidden = false;
    byId("art-level").value = w.c.level || "full";
    byId("art-pin-side").hidden = byId("art-unpin-side").hidden = !w.c.faction;
    art.pages = {};
    art.chosen = null;
    await artBrowse(w);
  }

  // SteamGridDB's pictures for the Slot select (M23-17): at most one `art
  // fill --choices` per click (20 requests at most), at level full, none
  // while another fill runs. "More" asks, on its own click only, for what
  // the last one left: the rest of its 20, else the next 20.
  async function artBrowse(w) {
    if (!w) return;
    const slot = byId("art-slot").value || "background";
    const b = art.pages[slot];
    let note = "";
    if (w.c.level == "full" && !art.filling && (!b || b.left || b.more)) {
      const page = !b ? 0 : b.left ? b.page : b.page + 1;
      art.filling = true;
      try {
        const got = await runJson(["art", "fill"], { choices: true, slot: slot, page: page }, true, true);
        const r = got.data || {};
        const left = objects(r.items).filter((i) => i.state === "not_fetched").length;
        note = got.error || r.problem;
        art.pages[slot] = { page: page, more: r.more === true, left: r.requests > 0 ? left : 0 };
      } finally {
        art.filling = false;
      }
    }
    art.got = await runJson(["art", "choices"], w.p, false, true);
    artGrid(note);
  }

  // The grid: the stored pictures offered for the Slot select. No request.
  function artGrid(note) {
    const slot = byId("art-slot").value || "background";
    const b = art.pages[slot];
    const got = art.got || {};
    const more = byId("art-more");
    const keep = art.chosen;
    byId("art-grid").replaceChildren();
    artChosen(null);
    more.hidden = byId("art-level").value != "full" || (b && !b.left && !b.more);
    more.textContent = !b ? "Show SteamGridDB's pictures" : b.left ? "Get the other " + b.left : "More";
    byId("art-note").textContent = b && b.left
      ? b.left + (b.left > 1 ? " more pictures wait" : " more picture waits") + " for the next click: press Get the other " + b.left + "."
      : visible(note || got.error);
    for (const i of objects(got.data && got.data.images)) {
      if (Array.isArray(i.slots) && !i.slots.includes(slot)) continue;
      const e = i.entry || {};
      const c = { state: "ready", sha256: e.sha256, kind: e.kind, url: i.url };
      if (!artAddress(c)) continue;
      const tile = make("button");
      tile.className = "art-tile";
      const box = artBox("art-thumb");
      artInto(box, c);
      tile.append(box, make("span", artBy(e)));
      tile.addEventListener("click", () => artChosen(e, tile));
      byId("art-grid").appendChild(tile);
      if (keep && keep.sha256 === e.sha256) artChosen(e, tile); // the choice outlives a slot change
    }
  }

  // Who made a picture, by where the store says it came from.
  function artBy(e) {
    if (e.source === "install") return "Your game folder";
    if (e.source === "player") return "Yours";
    if (e.source !== "steamgriddb") return "";
    return typeof e.author === "string" ? "By " + visible(e.author) : "From SteamGridDB";
  }

  function artChosen(e, tile) {
    art.chosen = e;
    for (const t of byId("art-grid").children) t.classList.toggle("on", t === tile);
    const m = e && typeof e.asset_id == "string" && /^(hero|grid|logo|icon)-([1-9]\d{0,9})$/.exec(e.asset_id);
    const url = m && m[2] < 2 ** 31 ? linkOrigins.get("steamgriddb") + "/" + m[1] + "/" + m[2] : "";
    pointOutside(byId("art-source"), url, "steamgriddb");
  }

  async function artChange(command, params, side) {
    const w = artWho();
    if (!w || (side && !w.c.faction)) return;
    if (side != null) Object.assign(params, { slot: byId("art-slot").value }, side ? { faction: w.c.faction } : w.p);
    const got = await runJson(command, params, false, true);
    byId("art-note").textContent = visible(got.error);
    if (command[1] === "level") crew.icons = new Map();
    art.asked = null;
    artLoadAll();
    await art.asked;
    await artReadOne(w);
    artPaint();
    return got;
  }

  // A SteamGridDB thumbnail pinned to a large slot stands for its full
  // size: that pin click alone runs one `art fill` for the character shown,
  // at level full, none while another fill runs (M23-17), and that is said
  // (M24-04).
  async function artPin(side) {
    const e = art.chosen;
    const got = e && (await artChange(["art", "pin"], { image: e.sha256 }, side));
    const w = artWho();
    if (got && !got.error && w && w.c.level == "full" && e.thumb === true &&
      e.source === "steamgriddb" && ["background", "hero", "logo"].includes(byId("art-slot").value)) {
      if (!art.filling) return artFillFor(w.p);
      byId("art-note").textContent = "Pinned. Another download is running, so its full size was not fetched: pin it again when that one ends.";
    }
  }
  // Use my image (M25-04): the chosen or dropped file's bytes go as the
  // body of `POST /api/art/add`, which runs `art add -` for the Slot select's
  // slot and this character; the command checks the picture, keeps it and
  // pins it. The page reads no byte of it and builds no address from it.
  const ART_ADD_MAX = 6 * 1024 * 1024;
  async function artAdd(file) {
    const w = artWho();
    const note = byId("art-note");
    if (!w || !file) return;
    if (file.size > ART_ADD_MAX) {
      note.textContent = "That picture is larger than 6 MB; save a smaller copy and add that.";
      return;
    }
    const query = new URLSearchParams({ slot: byId("art-slot").value || "background" });
    for (const [k, v] of Object.entries(w.p)) if (typeof v === "string" && v) query.set(k, v);
    note.textContent = "Adding your picture…";
    const posted = await postPicture(query, file);
    const r = posted.result;
    const said = posted.error || (r.exit_code !== 0 && (String(r.stderr || "").trim() || "wowlab art add ended without a message."));
    if (said) {
      note.textContent = visible(said);
      return;
    }
    art.asked = null;
    artLoadAll();
    await art.asked;
    await artReadOne(w);
    artPaint();
    art.got = await runJson(["art", "choices"], w.p, false, true);
    artGrid("Added your picture and pinned it for this character.");
  }
  const artDrop = byId("art-drop");
  byId("art-mine").addEventListener("click", () => byId("art-file").click());
  byId("art-file").addEventListener("change", (v) => {
    const file = v.target.files && v.target.files[0];
    v.target.value = "";
    artAdd(file);
  });
  artDrop.addEventListener("dragover", (v) => {
    v.preventDefault();
    artDrop.classList.add("over");
  });
  artDrop.addEventListener("dragleave", () => artDrop.classList.remove("over"));
  artDrop.addEventListener("drop", (v) => {
    v.preventDefault();
    artDrop.classList.remove("over");
    artAdd(v.dataTransfer && v.dataTransfer.files && v.dataTransfer.files[0]);
  });
  byId("art-slot").addEventListener("change", () => artGrid(""));
  for (const [id, f] of [["open", artChoose], ["more", () => artBrowse(artWho())], ["pin-me", () => artPin(false)], ["pin-side", () => artPin(true)],
    ["unpin-me", () => artChange(["art", "unpin"], {}, false)], ["unpin-side", () => artChange(["art", "unpin"], {}, true)]]) {
    byId("art-" + id).addEventListener("click", f);
  }
  byId("art-level").addEventListener("change", (v) => {
    if (/^(full|install|off)$/.test((v = v.target.value))) artChange(["art", "level"], { level: v });
  });

  // ─── the dressing-room link (M15-02, §16.3's amendment of 2026-10-19) ───
  // `dressing` is `{url, site, note}` or `{items, note}`. The address becomes
  // the static link's href only when `outsideAddress` passes it for Wowhead,
  // the site `dressing_sites.toml` names; anything else leaves the link
  // hidden with no href, and says so. The fallback is the item ids as text,
  // with a Copy button.
  function dressingAddress(value) {
    return outsideAddress(value, "wowhead");
  }

  function clearDressing() {
    const link = byId("char-dressing-link");
    link.removeAttribute("href");
    link.hidden = true;
    link.title = "";
    byId("char-dressing-short").textContent = "";
    byId("char-dressing-note").textContent = "";
    byId("char-dressing-items").replaceChildren();
    byId("char-dressing-items").hidden = true;
    byId("char-dressing").hidden = true;
  }

  function drawDressing(dressing) {
    clearDressing();
    if (!dressing || typeof dressing !== "object") return;
    const note = typeof dressing.note === "string" ? visible(dressing.note) : "";
    byId("char-dressing").hidden = false;
    if (typeof dressing.url === "string") {
      const checked = dressingAddress(dressing.url);
      if (checked === null) {
        byId("char-dressing-note").textContent =
          "The dressing-room address in the report is not one this page links to, so no link is shown.";
        return;
      }
      const site = visible(String(dressing.site));
      const link = byId("char-dressing-link");
      pointLink(link, checked);
      link.title = site + ": this character dressed, in its dressing room, in a new tab";
      link.hidden = false;
      // One short line beside the link; what the address carries (the
      // report's note) is under About this data.
      byId("char-dressing-short").textContent = "Opens " + site + " in your browser; wowlab sends nothing.";
      byId("char-dressing-note").textContent = note;
      return;
    }
    byId("char-dressing-note").textContent = note;
    const items = (Array.isArray(dressing.items) ? dressing.items : []).filter((i) => typeof i === "string");
    if (!items.length) return;
    const box = byId("char-dressing-items");
    const text = items.map(visible).join(" ");
    const ids = make("code", text);
    ids.className = "dressing-ids";
    box.append(make("span", "Item ids: "), ids, copyButton(text, "Copy the item ids"));
    box.hidden = false;
  }

  // ─── See my look: the character on Purist (M21-06) ───
  // `purist` is `{url, site_name, left_out}` or `{why}`. The address becomes
  // the static link's href only when `outsideAddress` passes it for the
  // site "purist" of the allowlist; anything else leaves the link hidden
  // with no href. What the address leaves out, or why there is none, is a
  // line under About this data.
  function clearPurist() {
    const look = byId("char-purist-link");
    look.removeAttribute("href");
    look.hidden = true;
    look.title = "";
    byId("char-purist-note").textContent = "";
  }

  function drawPurist(purist) {
    clearPurist();
    if (!purist || typeof purist !== "object") return;
    const note = byId("char-purist-note");
    if (typeof purist.url !== "string") {
      if (typeof purist.why === "string") note.textContent = "No See my look link: " + visible(purist.why) + ".";
      return;
    }
    const address = outsideAddress(purist.url, "purist");
    if (address === null) {
      note.textContent = "The look's address in the report is not one this page links to, so no link is shown.";
      return;
    }
    const look = byId("char-purist-link");
    pointLink(look, address);
    look.title = "Purist: your look, in a new tab; wowlab sends nothing";
    look.hidden = false;
    const left = (Array.isArray(purist.left_out) ? purist.left_out : []).filter((w) => typeof w === "string");
    if (left.length) note.textContent = "See my look leaves out " + left.map(visible).join("; ") + ".";
  }

  // ─── addresses the player saved (M21-03) ───
  // `char gear --json`'s `saved_links`: what `char link set` kept for this
  // character (a ForeverTwinking page or build, a Warcraft Logs report),
  // each in its own static link of page.html. An address that does not pass
  // `outsideAddress` for its site is shown as plain text, never as a link.
  // Adding or forgetting one runs `char link set` or `char link forget`:
  // the plan first, then Confirm with the server's token, as the Crew tab's
  // changes do. The address typed goes to the CLI as an argument and is
  // checked there; nothing here reads it as a URL.
  const SAVED_SLOTS = [
    { site: "forevertwinking", kind: "profile", id: "char-saved-ft-profile" },
    { site: "forevertwinking", kind: "build", id: "char-saved-ft-build" },
    { site: "warcraftlogs", kind: "report", id: "char-saved-wcl-report" },
  ];
  const saved = { params: null, pending: null, seq: 0 };

  // Not a live region: the tab's status line (`charSay`) is its only one.
  function savedSay(text, isError) {
    const node = byId("char-saved-status");
    node.textContent = text;
    node.classList.toggle("error", Boolean(isError));
  }

  function clearSavedConfirm() {
    saved.pending = null;
    byId("char-saved-confirm-box").hidden = true;
    byId("char-saved-plan-lines").textContent = "";
    byId("char-saved-plan-lines").hidden = true;
    byId("char-saved-confirm-note").textContent = "";
    const button = byId("char-saved-confirm");
    button.hidden = true;
    button.disabled = true;
  }

  function clearSavedSlots() {
    for (const slot of SAVED_SLOTS) {
      const link = byId(slot.id);
      link.removeAttribute("href");
      link.hidden = true;
      byId(slot.id + "-text").textContent = "";
      byId(slot.id + "-box").hidden = true;
    }
    byId("char-saved-none").hidden = false;
  }

  function clearSaved() {
    saved.params = null;
    saved.seq += 1;
    clearSavedConfirm();
    clearSavedSlots();
    byId("char-saved-address").value = "";
    savedSay("", false);
    byId("char-saved").hidden = true;
  }

  // The character's saved addresses: one per slot, the first of each site
  // and kind. `params` is the pick's (character, account, flavor).
  function drawSaved(rows, params) {
    clearSavedSlots();
    saved.params = params && typeof params === "object" ? Object.assign({}, params) : null;
    byId("char-saved").hidden = saved.params === null;
    const list = Array.isArray(rows) ? rows.filter((r) => r && typeof r === "object") : [];
    let any = false;
    for (const slot of SAVED_SLOTS) {
      const row = list.find((r) => r.site === slot.site && r.kind === slot.kind);
      if (!row || typeof row.url !== "string") continue;
      any = true;
      byId(slot.id + "-box").hidden = false;
      const checked = outsideAddress(row.url, slot.site);
      if (checked === null) {
        byId(slot.id + "-text").textContent = visible(row.url) + " (not shown as a link: it is not an address this page links to)";
        continue;
      }
      const link = byId(slot.id);
      pointLink(link, checked);
      link.hidden = false;
    }
    byId("char-saved-none").hidden = any;
    // The Profiles row's ForeverTwinking link follows what is saved (M21-04).
    drawProfileFt(list);
  }

  // The plan run of one change; Confirm is offered only when the server
  // minted a token for it and the plan changes something.
  async function savedPlan(command, extra) {
    if (saved.params === null) return;
    const seq = ++saved.seq;
    clearSavedConfirm();
    savedSay("Working out what would change…", false);
    const params = withFlavor(command, Object.assign({}, saved.params, extra));
    const reply = await postRun({ command: command, params: params });
    if (seq !== saved.seq) return;
    if (reply.error) {
      savedSay(reply.error, true);
      return;
    }
    const result = reply.result;
    const offer = result.confirm && result.confirm.stage === "plan" ? result.confirm : null;
    const token = offer && typeof offer.token === "string" && offer.token ? offer.token : null;
    let report = null;
    try {
      report = JSON.parse(result.stdout);
    } catch (_) {
      // no report: the command's own words say why
    }
    if (!token || !report || report.changed !== true) {
      const nothing = result.exit_code === 0 && Boolean(report) && report.changed === false;
      const text = String(result.stderr || "").trim();
      savedSay(nothing ? "Nothing would change: it is already so." : text ? shown(text) : "This change could not be planned.", !nothing);
      return;
    }
    saved.pending = { command: command, params: params, token: token };
    savedSay("", false);
    const lines = Array.isArray(report.plan_lines) ? report.plan_lines.filter((l) => typeof l === "string") : [];
    const planLines = byId("char-saved-plan-lines");
    planLines.textContent = lines.map(visible).join("\n");
    planLines.hidden = lines.length === 0;
    byId("char-saved-confirm-note").textContent = "Confirm changes only wowlab's own list of your links; nothing in the game folder changes.";
    const button = byId("char-saved-confirm");
    button.hidden = false;
    button.disabled = false;
    byId("char-saved-confirm-box").hidden = false;
  }

  async function savedConfirm() {
    const plan = saved.pending;
    if (plan === null) return;
    saved.pending = null;
    const seq = ++saved.seq;
    const button = byId("char-saved-confirm");
    button.disabled = true;
    button.hidden = true;
    savedSay("Saving…", false);
    const reply = await postRun({ command: plan.command, params: plan.params, confirm: plan.token });
    if (seq !== saved.seq) return;
    byId("char-saved-confirm-box").hidden = true;
    if (reply.error) {
      savedSay(reply.error, true);
      return;
    }
    const result = reply.result;
    let report = null;
    try {
      report = JSON.parse(result.stdout);
    } catch (_) {
      // no report: a refusal, said below
    }
    if (result.exit_code !== 0 || !report || !Array.isArray(report.links)) {
      const text = String(result.stderr || "").trim();
      savedSay(text ? shown(text) : "The change was not made.", true);
      return;
    }
    drawSaved(report.links, saved.params);
    byId("char-saved-address").value = "";
    savedSay(plan.command[2] === "set" ? "Saved." : "Forgotten.", false);
  }

  byId("char-saved-plan").addEventListener("click", () => {
    const address = byId("char-saved-address").value.trim();
    if (!address) {
      savedSay("Paste an address first.", true);
      return;
    }
    savedPlan(["char", "link", "set"], { address: address });
  });
  byId("char-saved-confirm").addEventListener("click", () => savedConfirm());
  for (const slot of SAVED_SLOTS) {
    byId(slot.id + "-forget").addEventListener("click", () =>
      savedPlan(["char", "link", "forget"], { site: slot.site, kind: slot.kind }),
    );
  }

  // ─── Today, the note and Save a copy (M25-15) ───
  // `char gear --json`'s `today`: a strip under the banner with what the
  // files said at the last logout or /reload (`saved_ns`, the time shown).
  // Bags only when Syndicator's last save shows them nearly full (general
  // bags when the cached item table tells them apart, else every bag, said
  // so); each profession's skill against its trained rank's cap; rested XP
  // never, since no file records it yet (`rested_absent`). The player's note, kept
  // by `char note set|clear` through the plan and Confirm, as the saved
  // links are. "Save a copy of this character" runs `profile save NAME
  // --subtree <the character's folder>`, the command the Commands tab
  // would run, after a Confirm on the page (it writes only wowlab's
  // backups, never the game folder).
  const today = { params: null, flavor: null, backup: null, pending: null, copy: null, seq: 0 };

  function noteSay(text, isError) {
    const node = byId("char-note-status");
    node.textContent = text;
    node.classList.toggle("error", Boolean(isError));
  }

  function copySay(text, isError) {
    const node = byId("char-copy-status");
    node.textContent = text;
    node.classList.toggle("error", Boolean(isError));
  }

  function clearNoteConfirm() {
    today.pending = null;
    byId("char-note-confirm-box").hidden = true;
    byId("char-note-plan-lines").textContent = "";
    byId("char-note-plan-lines").hidden = true;
    const button = byId("char-note-confirm");
    button.hidden = true;
    button.disabled = true;
  }

  function clearCopyConfirm() {
    today.copy = null;
    byId("char-copy-confirm-box").hidden = true;
    byId("char-copy-plan").textContent = "";
    byId("char-copy-confirm").disabled = true;
  }

  function clearToday() {
    today.params = null;
    today.flavor = null;
    today.backup = null;
    today.seq += 1;
    clearNoteConfirm();
    clearCopyConfirm();
    byId("char-today-items").replaceChildren();
    byId("char-today-items").hidden = true;
    byId("char-today-when").textContent = "";
    byId("char-today-when").hidden = true;
    byId("char-note-text").textContent = "";
    byId("char-note-text").hidden = true;
    byId("char-note-input").value = "";
    noteSay("", false);
    copySay("", false);
    byId("char-copy-button").hidden = true;
    byId("char-today").hidden = true;
  }

  // A profession's words: "Tailoring: 133, 17 to this rank's cap of 150".
  function todayProfession(p) {
    const name = hubStr(p.name) ? visible(p.name) : typeof p.skill_line === "number" ? "Skill line " + p.skill_line : "A profession";
    const left = p.to_cap === 0 ? "at this rank's cap of " + p.max_rank : p.to_cap + " to this rank's cap of " + p.max_rank;
    return name + ": " + p.rank + ", " + left;
  }

  // The bags' words: the general bags when they are known, else every bag, said so.
  function todayBags(bags) {
    if (bags.general_only === true && typeof bags.general_free === "number" && typeof bags.general_slots === "number") {
      return "Bags nearly full: " + bags.general_free + " of " + bags.general_slots + " slots free in general bags";
    }
    return "Bags nearly full: " + bags.free + " of " + bags.slots + " slots free (all bags, profession bags included)";
  }

  function drawTodayItems(data) {
    const list = byId("char-today-items");
    list.replaceChildren();
    const bags = charObj(data.bags);
    if (bags.nearly_full === true && typeof bags.free === "number" && typeof bags.slots === "number") {
      const item = make("li", todayBags(bags));
      item.className = "today-item today-bags";
      item.title = "As Syndicator last saved them, at logout or /reload";
      list.appendChild(item);
    }
    const profs = Array.isArray(data.professions) ? objects(data.professions) : [];
    for (const p of profs) {
      if (typeof p.to_cap !== "number" || typeof p.rank !== "number" || typeof p.max_rank !== "number") continue;
      const item = make("li", todayProfession(p));
      item.className = "today-item today-prof";
      list.appendChild(item);
    }
    list.hidden = list.children.length === 0;
    const when = byId("char-today-when");
    when.textContent = list.hidden ? "" : "As of your last logout or /reload (" + localTime(data.saved_ns) + ")";
    when.hidden = list.hidden;
  }

  function drawNote(note) {
    const text = note && typeof note === "object" && typeof note.text === "string" ? note.text : null;
    const shownNote = byId("char-note-text");
    // The player's own line breaks and tabs stay; anything else unsafe is shown as its code.
    const kept = (t) => t.split("\n").map((line) => line.split("\t").map(visible).join("\t")).join("\n");
    shownNote.textContent = text === null ? "" : kept(text);
    shownNote.hidden = text === null;
    byId("char-note-input").value = text === null ? "" : text;
  }

  // The pick's Today strip; `params` is the pick's (character, account,
  // flavor), `flavor` the flavor folder the report was read in.
  function drawToday(data, params, flavor) {
    clearToday();
    if (!data || typeof data !== "object" || !params || typeof params !== "object") return;
    today.params = Object.assign({}, params);
    today.flavor = hubStr(flavor) ? flavor : null;
    drawTodayItems(data);
    drawNote(data.note);
    if (hubStr(data.note_absent)) noteSay(shown(data.note_absent), true);
    const backup = charObj(data.backup);
    if (hubStr(backup.subtree) && hubStr(backup.name_stem)) {
      const names = (v) => (Array.isArray(v) ? v.filter((x) => typeof x === "string" && x !== "") : []);
      today.backup = { subtree: backup.subtree, stem: backup.name_stem, files: names(backup.files), folders: names(backup.folders) };
      byId("char-copy-button").hidden = false;
    }
    byId("char-today").hidden = false;
  }

  // The plan run of `char note set` or `clear`; Confirm only with the
  // server's token and a plan that changes something.
  async function notePlan(command, extra) {
    if (today.params === null) return;
    const seq = ++today.seq;
    clearNoteConfirm();
    noteSay("Working out what would change…", false);
    const params = withFlavor(command, Object.assign({}, today.params, extra));
    const reply = await postRun({ command: command, params: params });
    if (seq !== today.seq) return;
    if (reply.error) {
      noteSay(reply.error, true);
      return;
    }
    const result = reply.result;
    const offer = result.confirm && result.confirm.stage === "plan" ? result.confirm : null;
    const token = offer && typeof offer.token === "string" && offer.token ? offer.token : null;
    let report = null;
    try {
      report = JSON.parse(result.stdout);
    } catch (_) {
      // no report: the command's own words say why
    }
    if (!token || !report || report.changed !== true) {
      const nothing = result.exit_code === 0 && Boolean(report) && report.changed === false;
      const text = String(result.stderr || "").trim();
      noteSay(nothing ? "Nothing would change: it is already so." : text ? shown(text) : "This change could not be planned.", !nothing);
      return;
    }
    today.pending = { command: command, params: params, token: token };
    noteSay("Confirm changes only wowlab's own file of your notes; nothing in the game folder changes.", false);
    const lines = Array.isArray(report.plan_lines) ? report.plan_lines.filter((l) => typeof l === "string") : [];
    const planLines = byId("char-note-plan-lines");
    planLines.textContent = lines.map(visible).join("\n");
    planLines.hidden = lines.length === 0;
    const button = byId("char-note-confirm");
    button.hidden = false;
    button.disabled = false;
    byId("char-note-confirm-box").hidden = false;
  }

  async function noteConfirm() {
    const plan = today.pending;
    if (plan === null) return;
    today.pending = null;
    const seq = ++today.seq;
    const button = byId("char-note-confirm");
    button.disabled = true;
    button.hidden = true;
    noteSay("Saving…", false);
    const reply = await postRun({ command: plan.command, params: plan.params, confirm: plan.token });
    if (seq !== today.seq) return;
    byId("char-note-confirm-box").hidden = true;
    if (reply.error) {
      noteSay(reply.error, true);
      return;
    }
    const result = reply.result;
    let report = null;
    try {
      report = JSON.parse(result.stdout);
    } catch (_) {
      // no report: a refusal, said below
    }
    if (result.exit_code !== 0 || !report || typeof report !== "object" || !("note" in report)) {
      const text = String(result.stderr || "").trim();
      noteSay(text ? shown(text) : "The change was not made.", true);
      return;
    }
    drawNote(report.note);
    noteSay(plan.command[2] === "set" ? "Saved." : "Cleared.", false);
  }

  // The profile name: the character's stem and the local time of the click,
  // YYYYMMDD-HHMMSS as the Addons page's copies carry it.
  function copyName(stem) {
    const now = new Date();
    const two = (n) => String(n).padStart(2, "0");
    return stem + "-" + now.getFullYear() + two(now.getMonth() + 1) + two(now.getDate()) + "-" +
      two(now.getHours()) + two(now.getMinutes()) + two(now.getSeconds());
  }

  function copyPlan() {
    if (today.backup === null) return;
    clearCopyConfirm();
    copySay("", false);
    const name = copyName(today.backup.stem);
    const params = { name: name, subtree: [today.backup.subtree] };
    if (today.flavor) params.flavor = today.flavor;
    today.copy = { params: params };
    byId("char-copy-plan").textContent = copyWords(today.backup, name);
    byId("char-copy-confirm").disabled = false;
    byId("char-copy-confirm-box").hidden = false;
  }

  // What the copy holds, from what the character's folder held when it was
  // listed, and what it does not: `profile save --subtree` takes that one
  // folder, less the lab-addon's own record.
  function copyWords(backup, name) {
    const held = backup.files.map(visible);
    if (backup.folders.includes("SavedVariables")) held.push("SavedVariables (your addons' saved data for this character)");
    for (const f of backup.folders) if (f !== "SavedVariables") held.push(visible(f));
    const what = held.length ? held.join(", ") : "nothing yet: the folder is empty";
    return "Keeps this character's folder (" + visible(backup.subtree) + ") in wowlab's own store, as " + name + ": " +
      what + ". Not in the copy: the account's shared settings, key bindings and macros, other characters, your " +
      "addons themselves, the lab-addon's own record and the game. A copy holds what the game last saved, at your " +
      "last logout or /reload. Nothing in your game folder changes; wowlab profile apply " + name + " puts it back.";
  }

  async function copyConfirm() {
    const plan = today.copy;
    if (plan === null) return;
    clearCopyConfirm();
    const seq = ++today.seq;
    copySay("Saving a copy…", false);
    const reply = await runJson(["profile", "save"], plan.params);
    if (seq !== today.seq) return;
    const report = reply.data;
    const profile = report && typeof report === "object" ? charObj(report.profile) : {};
    if (reply.error || !hubStr(profile.name)) {
      copySay(reply.error ? shown(reply.error) : "The copy was not saved.", true);
      return;
    }
    const files = typeof profile.files === "number" ? " (" + profile.files + (profile.files === 1 ? " file)" : " files)") : "";
    // `profile save`'s own caveat (it could not confirm the game was closed), when it gives one.
    const note = hubStr(reply.note) ? " " + shown(reply.note) : "";
    copySay("Saved a copy as the profile " + visible(profile.name) + files + "." + note, false);
  }

  byId("char-note-plan").addEventListener("click", () => {
    const text = byId("char-note-input").value;
    if (!text.trim()) {
      noteSay("Write a note first, or clear it.", true);
      return;
    }
    notePlan(["char", "note", "set"], { text: text });
  });
  byId("char-note-clear").addEventListener("click", () => notePlan(["char", "note", "clear"], {}));
  byId("char-note-confirm").addEventListener("click", () => noteConfirm());
  byId("char-copy-button").addEventListener("click", () => copyPlan());
  byId("char-copy-confirm").addEventListener("click", () => copyConfirm());
  byId("char-copy-cancel").addEventListener("click", () => {
    clearCopyConfirm();
    copySay("", false);
  });

  // ─── profile and guild links (M21-04) ───
  // `char gear --json`'s `links` (and `char kept`'s gear): the character's
  // armory page, the Journey Companion's lookup and, once the ruleset is
  // known, Raider.IO, each `{link, label, url}` or `{link, label, why}`, and
  // the guild with its armory page. Each address goes to its own static link
  // of page.html, only when `outsideAddress` passes it for that link's site;
  // a link with none says why, beside the row. The ForeverTwinking link is
  // the address the player saved (`saved_links`), never one built here.
  const PROFILE_SLOTS = [
    { link: "armory_character", site: "blizzard", id: "char-profile-armory" },
    { link: "journey", site: "journey", id: "char-profile-journey" },
    { link: "raiderio", site: "raiderio", id: "char-profile-raiderio" },
  ];
  const NOT_LINKED = "its address is not one this page links to";

  function hideOutside(anchor) {
    anchor.removeAttribute("href");
    anchor.hidden = true;
  }

  // Points one static link at an address `outsideAddress` passes for `site`
  // and shows it; else hides it with no href. True when it is drawn.
  function pointOutside(anchor, url, site) {
    const checked = outsideAddress(url, site);
    if (checked === null) {
      hideOutside(anchor);
      return false;
    }
    pointLink(anchor, checked);
    anchor.hidden = false;
    return true;
  }

  function clearProfiles() {
    for (const slot of PROFILE_SLOTS) hideOutside(byId(slot.id));
    hideOutside(byId("char-profile-ft"));
    byId("char-profiles-why").textContent = "";
    byId("char-profiles").hidden = true;
    const guild = byId("char-guild-link");
    hideOutside(guild);
    guild.textContent = "";
    byId("char-guild-text").textContent = "";
    byId("char-guild").hidden = true;
  }

  // The saved ForeverTwinking page of the character, from `saved_links`.
  function drawProfileFt(rows) {
    const anchor = byId("char-profile-ft");
    hideOutside(anchor);
    const list = Array.isArray(rows) ? rows.filter((r) => r && typeof r === "object") : [];
    const row = list.find((r) => r.site === "forevertwinking" && r.kind === "profile");
    if (row && typeof row.url === "string") pointOutside(anchor, row.url, "forevertwinking");
  }

  function drawProfiles(made, savedRows) {
    clearProfiles();
    const given = charObj(made);
    const list = Array.isArray(given.profiles) ? given.profiles.filter((r) => r && typeof r === "object") : [];
    // Each reason once, with the links it holds back ("Armory and Journey
    // Companion: no link (the character's region is not known)").
    const missing = new Map();
    for (const slot of PROFILE_SLOTS) {
      const row = list.find((r) => r.link === slot.link);
      if (!row) continue;
      const label = typeof row.label === "string" && row.label ? visible(row.label) : slot.link;
      let why = null;
      if (typeof row.url === "string") {
        if (pointOutside(byId(slot.id), row.url, slot.site)) continue;
        why = NOT_LINKED;
      } else {
        why = typeof row.why === "string" && row.why ? visible(row.why) : "no reason given";
      }
      if (!missing.has(why)) missing.set(why, []);
      missing.get(why).push(label);
    }
    drawProfileFt(savedRows);
    byId("char-profiles-why").textContent = Array.from(missing, ([why, labels]) => labels.join(" and ") + ": no link (" + why + ")").join("; ");
    byId("char-profiles").hidden = false;
    drawGuild(given);
  }

  // The guild line: shown only when the record names a guild; its name is
  // the armory link, or plain text with why there is none.
  function drawGuild(given) {
    const name = typeof given.guild === "string" && given.guild ? visible(given.guild) : null;
    if (name === null) return;
    const link = charObj(given.guild_link);
    const anchor = byId("char-guild-link");
    byId("char-guild").hidden = false;
    if (typeof link.url === "string" && pointOutside(anchor, link.url, "blizzard")) {
      anchor.textContent = name;
      return;
    }
    const why = typeof link.url === "string" ? NOT_LINKED : typeof link.why === "string" && link.why ? visible(link.why) : "no reason given";
    byId("char-guild-text").textContent = name + " (no link: " + why + ")";
  }

  // ─── Copy for WoWSims (M21-08) ───
  // `char sim-export --json`, run only when the button is clicked, for the
  // character picked from the game folder (never one kept only in a backup,
  // and never with --out: the server refuses it). Its `sim.text` is shown
  // as text beside a Copy button that copies it exactly; what the export
  // leaves out is listed, and its note shown, each in the report's words. The page
  // fetches nothing outside its own server: the player pastes the text into
  // WoWSims themselves, or opens the same export with Open in WoWSims (below).
  function clearSim() {
    character.simSeq += 1;
    const button = byId("char-sim-button");
    button.hidden = true;
    button.disabled = false;
    button.setAttribute("aria-expanded", "false");
    byId("char-sim").hidden = true;
    byId("char-sim-status").textContent = "";
    byId("char-sim-text").textContent = "";
    byId("char-sim-text").hidden = true;
    byId("char-sim-copy").replaceChildren();
    byId("char-sim-left").replaceChildren();
    byId("char-sim-left").hidden = true;
    byId("char-sim-note").textContent = "";
    clearSimLink();
  }

  // ─── Open in WoWSims (M22-17) ───
  // The same report's `link`: `{url, note, left_out}`, or `{why, note}`. Its
  // address becomes the static link's href only when `outsideAddress` passes
  // it for the site "wowsims" of the allowlist; anything else leaves the link
  // hidden with no href, and says why. Nothing is fetched: the player's
  // browser opens the sim on a click, with the settings after the `#`.
  const SIM_SITE = "wowsims";

  function clearSimLink() {
    const open = byId("char-sim-open");
    open.removeAttribute("href");
    open.hidden = true;
    open.title = "";
    byId("char-sim-open-note").textContent = "";
  }

  function drawSimLink(given) {
    clearSimLink();
    if (!given || typeof given !== "object") return;
    const note = byId("char-sim-open-note");
    if (typeof given.url !== "string") {
      if (typeof given.why === "string") note.textContent = "No Open in WoWSims link: " + visible(given.why) + ".";
      return;
    }
    const checked = outsideAddress(given.url, SIM_SITE);
    if (checked === null) {
      note.textContent = "The WoWSims address in the report is not one this page links to, so no link is shown.";
      return;
    }
    const open = byId("char-sim-open");
    pointLink(open, checked);
    const carried = (Array.isArray(given.carries) ? given.carries : []).filter((c) => c === "gear" || c === "talents");
    open.title = carried.length
      ? "Opens WoWSims in a new tab with this character's " + carried.join(" and ")
      : "Opens WoWSims in a new tab";
    open.hidden = false;
    const left = objects(given.left_out).filter((l) => typeof l.what === "string" && typeof l.why === "string");
    const words = typeof given.note === "string" ? visible(given.note) : "";
    const missing = left.map((l) => visible(l.what) + ": " + visible(l.why)).join("; ");
    note.textContent = missing ? words + " Not in the link: " + missing + "." : words;
  }

  async function loadSim() {
    const params = character.params;
    if (!params || character.kept) return;
    const seq = character.seq;
    const mine = ++character.simSeq;
    const button = byId("char-sim-button");
    button.disabled = true;
    button.setAttribute("aria-expanded", "true");
    byId("char-sim").hidden = false;
    byId("char-sim-text").hidden = true;
    byId("char-sim-copy").replaceChildren();
    byId("char-sim-left").replaceChildren();
    byId("char-sim-left").hidden = true;
    byId("char-sim-note").textContent = "";
    clearSimLink();
    byId("char-sim-status").textContent = "Writing the export…";
    const reply = await runJson(["char", "sim-export"], params);
    if (seq !== character.seq || mine !== character.simSeq) return;
    button.disabled = false;
    const report = reply.data;
    const sim = report && typeof report === "object" ? report.sim : null;
    if (reply.error || !sim || typeof sim !== "object" || typeof sim.text !== "string" || !sim.text) {
      byId("char-sim-status").textContent = reply.error
        ? shown(reply.error)
        : "wowlab char sim-export printed something this page does not know.";
      return;
    }
    byId("char-sim-status").textContent = "The character as WoWSims' Addon Import reads it:";
    const text = byId("char-sim-text");
    text.textContent = visible(sim.text);
    text.hidden = false;
    byId("char-sim-copy").replaceChildren(copyButton(sim.text, "Copy the WoWSims export"));
    const left = objects(sim.left_out).filter((l) => typeof l.what === "string" && typeof l.why === "string");
    if (left.length) {
      const list = byId("char-sim-left");
      for (const l of left) list.appendChild(make("li", "Left out: " + visible(l.what) + ": " + visible(l.why)));
      list.hidden = false;
    }
    // The report's own note, word for word as the CLI and --json give it:
    // where to paste, what WoWSims warns, and that the import is not yet confirmed.
    byId("char-sim-note").textContent = typeof sim.note === "string" ? visible(sim.note) : "";
    drawSimLink(report.link);
  }

  byId("char-sim-button").addEventListener("click", () => {
    loadSim();
  });

  // ─── SimulationCraft profile (M25-36) ───
  // `char simc --json`, run only when the button is clicked, for the
  // character picked from the game folder (never one kept only in a backup,
  // and never with --out: the server refuses it). Its `profile.text` is
  // shown as text beside a Copy button that copies it exactly; what the
  // profile leaves out is listed, and its note shown, each in the report's
  // words. wowlab runs no simc: the player pastes the profile into the
  // SimulationCraft they built themselves.
  function clearSimc() {
    character.simcSeq += 1;
    const button = byId("char-simc-button");
    button.hidden = true;
    button.disabled = false;
    button.setAttribute("aria-expanded", "false");
    byId("char-simc").hidden = true;
    byId("char-simc-status").textContent = "";
    byId("char-simc-text").textContent = "";
    byId("char-simc-text").hidden = true;
    byId("char-simc-copy").replaceChildren();
    byId("char-simc-left").replaceChildren();
    byId("char-simc-left").hidden = true;
    byId("char-simc-note").textContent = "";
  }

  async function loadSimc() {
    const params = character.params;
    if (!params || character.kept) return;
    const seq = character.seq;
    const mine = ++character.simcSeq;
    const button = byId("char-simc-button");
    button.disabled = true;
    button.setAttribute("aria-expanded", "true");
    byId("char-simc").hidden = false;
    byId("char-simc-text").hidden = true;
    byId("char-simc-copy").replaceChildren();
    byId("char-simc-left").replaceChildren();
    byId("char-simc-left").hidden = true;
    byId("char-simc-note").textContent = "";
    byId("char-simc-status").textContent = "Writing the profile…";
    const reply = await runJson(["char", "simc"], params);
    if (seq !== character.seq || mine !== character.simcSeq) return;
    button.disabled = false;
    const report = reply.data;
    const profile = report && typeof report === "object" ? report.profile : null;
    if (reply.error || !profile || typeof profile !== "object" || typeof profile.text !== "string" || !profile.text) {
      byId("char-simc-status").textContent = reply.error
        ? shown(reply.error)
        : "wowlab char simc printed something this page does not know.";
      return;
    }
    byId("char-simc-status").textContent = "The character as a SimulationCraft profile for simc-forever:";
    const text = byId("char-simc-text");
    // Line by line: its line feeds are the profile's own; anything else unseen shows as a code.
    text.textContent = profile.text.split("\n").map(visible).join("\n");
    text.hidden = false;
    byId("char-simc-copy").replaceChildren(copyButton(profile.text, "Copy the SimulationCraft profile"));
    const left = objects(profile.left_out).filter((l) => typeof l.what === "string" && typeof l.why === "string");
    if (left.length) {
      const list = byId("char-simc-left");
      for (const l of left) list.appendChild(make("li", "Left out: " + visible(l.what) + ": " + visible(l.why)));
      list.hidden = false;
    }
    // The report's own note, word for word as the CLI and --json give it:
    // that simc-forever is built by the player and some class models are early.
    byId("char-simc-note").textContent = typeof profile.note === "string" ? visible(profile.note) : "";
  }

  byId("char-simc-button").addEventListener("click", () => {
    loadSimc();
  });

  // ─── Ask an assistant (M25-20) ───
  // `char advise --json` on a click writes the advice packet into wowlab's
  // data folder; its `text` is shown beside a Copy button that copies it
  // exactly. The player gives it to the assistant they use, by hand. The
  // proposal that comes back is dropped here (or chosen with the file
  // picker): the page reads the file's text and passes it to `char
  // proposal` as its TEXT argument, never a path (the server refuses
  // `--file`), and shows the verdict in the report's words. Nothing is
  // planned or written, and the page sends nothing anywhere but its server.
  // 30,000 bytes keeps a plain proposal inside the server's 64 KiB body and
  // a Windows command line; text that escapes to more in the request's JSON
  // (control characters, quotes) can still pass 64 KiB, and the server then
  // refuses the run, which the page shows as it shows any refused run.
  const ADVISE_MAX_BYTES = 30000;

  function clearAdvise() {
    character.adviseSeq += 1;
    const button = byId("char-advise-button");
    button.hidden = true;
    button.disabled = false;
    button.setAttribute("aria-expanded", "false");
    byId("char-advise").hidden = true;
    adviseStatus("", false);
    byId("char-advise-text").textContent = "";
    byId("char-advise-text").hidden = true;
    byId("char-advise-copy").replaceChildren();
    byId("char-advise-drop").hidden = true;
    byId("char-advise-result").replaceChildren();
  }

  // The packet's status line: an error is styled as one (M25-52). Not a
  // live region: the tab's one status line is char-status (M14-08).
  function adviseStatus(text, isError) {
    const node = byId("char-advise-status");
    node.textContent = text;
    node.classList.toggle("error", Boolean(isError));
  }

  async function loadAdvise() {
    const params = character.params;
    if (!params || character.kept) return;
    const seq = character.seq;
    const mine = ++character.adviseSeq;
    const button = byId("char-advise-button");
    button.disabled = true;
    button.setAttribute("aria-expanded", "true");
    byId("char-advise").hidden = false;
    byId("char-advise-text").hidden = true;
    byId("char-advise-copy").replaceChildren();
    byId("char-advise-drop").hidden = true;
    byId("char-advise-result").replaceChildren();
    adviseStatus("Writing the packet…", false);
    const reply = await runJson(["char", "advise"], params);
    if (seq !== character.seq || mine !== character.adviseSeq) return;
    button.disabled = false;
    const report = reply.data;
    if (reply.error || !report || typeof report !== "object" || typeof report.text !== "string" || !report.text) {
      adviseStatus(reply.error ? shown(reply.error) : "wowlab char advise printed something this page does not know.", true);
      return;
    }
    adviseStatus(
      "Copy this packet and give it to the assistant you use; wowlab sends it nowhere. Then drop the proposal it writes below.",
      false,
    );
    const text = byId("char-advise-text");
    // Line by line: its line feeds are the packet's own; anything else unseen shows as a code.
    text.textContent = report.text.split("\n").map(visible).join("\n");
    text.hidden = false;
    byId("char-advise-copy").replaceChildren(copyButton(report.text, "Copy the packet"));
    byId("char-advise-drop").hidden = false;
  }

  // The verdict is drawn in the panel and its first line said on the tab's
  // one status line (the tab has no other live region, M14-08); Copy
  // reports on the page's shared copy status, as every Copy does.
  function adviseSay(lead, items) {
    charSay(lead, false);
    const box = byId("char-advise-result");
    const nodes = [make("p", lead)];
    if (items && items.length) {
      const list = make("ul");
      for (const item of items) list.appendChild(make("li", item));
      nodes.push(list);
    }
    box.replaceChildren(...nodes);
  }

  async function checkProposal(file) {
    const params = character.params;
    if (!params || character.kept || !file || typeof file.arrayBuffer !== "function") return;
    const seq = character.seq;
    const mine = ++character.adviseSeq;
    const name = visible(typeof file.name === "string" && file.name ? file.name : "the file");
    if (typeof file.size !== "number" || file.size > ADVISE_MAX_BYTES) {
      adviseSay(name + " is larger than the page passes on (" + ADVISE_MAX_BYTES +
        " bytes). Check it in a terminal with wowlab char proposal --file.");
      return;
    }
    adviseSay("Checking " + name + "…");
    let bytes;
    try {
      bytes = await file.arrayBuffer();
    } catch (_) {
      bytes = null;
    }
    if (seq !== character.seq || mine !== character.adviseSeq) return;
    if (!bytes) {
      adviseSay(name + " could not be read.");
      return;
    }
    // Strict, as the command reads a file: bytes that are not UTF-8 are
    // refused here, never replaced, and a byte-order mark is kept.
    let text;
    try {
      text = new TextDecoder("utf-8", { fatal: true, ignoreBOM: true }).decode(bytes);
    } catch (_) {
      adviseSay(name + " is not UTF-8 text, so it is not a proposal.");
      return;
    }
    const reply = await runJson(["char", "proposal"], Object.assign({ text: text }, params), true);
    if (seq !== character.seq || mine !== character.adviseSeq) return;
    const report = reply.data;
    if (!report || typeof report !== "object" || typeof report.ok !== "boolean") {
      adviseSay(reply.error ? shown(reply.error) : "wowlab char proposal printed something this page does not know.");
      return;
    }
    if (report.ok) {
      const changes = objects(report.changes).filter((c) => typeof c.op === "string");
      adviseSay(
        name + " passes: " + pluralWord(changes.length, " change") + ". Nothing is planned or written yet.",
        changes.map((c) => {
          const fields = c.fields && typeof c.fields === "object" ? c.fields : {};
          const said = Object.keys(fields).filter((k) => typeof fields[k] === "string")
            .map((k) => k + " " + visible(fields[k]));
          return visible(c.op) + (said.length ? ": " + said.join(", ") : "");
        }),
      );
      return;
    }
    const reasons = objects(report.reasons).filter((r) => typeof r.rule === "string" && typeof r.detail === "string");
    adviseSay(
      name + " is refused: " + pluralWord(reasons.length, " reason") + ". Nothing is planned.",
      reasons.map((r) => {
        const where = [];
        if (Number.isInteger(r.change)) where.push("change " + (r.change + 1));
        if (Number.isInteger(r.line)) where.push("line " + r.line);
        return visible(r.rule) + (where.length ? " (" + where.join(", ") + ")" : "") + ": " + shown(r.detail);
      }),
    );
  }

  byId("char-advise-button").addEventListener("click", () => {
    loadAdvise();
  });
  // A drop must be allowed on `dragover`, and kept from opening the file.
  const adviseDrop = byId("char-advise-drop");
  adviseDrop.addEventListener("dragover", (event) => {
    event.preventDefault();
  });
  adviseDrop.addEventListener("drop", (event) => {
    event.preventDefault();
    const files = event.dataTransfer && event.dataTransfer.files;
    if (files && files.length) checkProposal(files[0]);
  });
  byId("char-advise-file").addEventListener("change", () => {
    const input = byId("char-advise-file");
    const files = input.files;
    if (files && files.length) checkProposal(files[0]);
    input.value = "";
  });

  // ─── Open my talents (M21-07) ───
  // `char gear --json`'s `talents`: WoW Forever Builds' talent calculator
  // with the talents of the spec active when the character last saved. Its
  // address becomes the static link's href only when `outsideAddress`
  // passes it for WoW Forever Builds (`TALENTS_SITE`, whatever site the
  // report names); else the report's reason is shown as text. When the
  // reason is that the game's talent tables are not downloaded
  // (`download`, for `download_build`), a button runs `wowlab db2 fetch`
  // for each of them that is one of `TALENT_TABLES`, then `char gear`
  // again, and draws its `talents`. Nothing is fetched
  // from the site: the player's browser opens it on a click.
  const talentsView = { params: null, seq: 0, fetching: false, download: [], build: null };
  // The only site this link goes to, and the only game tables its button
  // downloads (the talent layout tables `char gear` names); anything else a
  // report names is not offered.
  const TALENTS_SITE = "wowforeverbuilds";
  const TALENT_TABLES = ["TraitNode", "TraitNodeGroup", "TraitNodeGroupXTraitNode"];
  const GAME_BUILD = /^[0-9]{1,9}(\.[0-9]{1,9}){3}$/;

  function talentsSay(text) {
    byId("char-talents-why").textContent = text;
  }

  function clearTalents() {
    talentsView.seq += 1;
    talentsView.params = null;
    talentsView.download = [];
    talentsView.build = null;
    const link = byId("char-talents-link");
    link.removeAttribute("href");
    link.hidden = true;
    link.title = "";
    byId("char-talents-fetch").hidden = true;
    byId("char-talents-fetch").disabled = false;
    talentsSay("");
    byId("char-talents").hidden = true;
  }

  // `params` is the pick's (character, account, flavor), for the second read.
  function drawTalents(talents, params) {
    clearTalents();
    talentsView.params = params && typeof params === "object" ? Object.assign({}, params) : null;
    if (!talents || typeof talents !== "object") return;
    const made = charObj(talents.link);
    byId("char-talents").hidden = false;
    const site = typeof made.site_name === "string" && made.site_name ? visible(made.site_name) : "the talent calculator";
    if (typeof made.url === "string") {
      const checked = outsideAddress(made.url, TALENTS_SITE);
      if (checked === null) {
        talentsSay("The talents address in the report is not one this page links to, so no link is shown.");
        return;
      }
      const link = byId("char-talents-link");
      pointLink(link, checked);
      link.title = site + ": the talents of the spec active when the character last saved, in a new tab; wowlab sends nothing";
      link.hidden = false;
      return;
    }
    talentsSay("No talents link: " + (typeof made.why === "string" ? visible(made.why) : "the report says no more") + ".");
    // A list naming any other table is not offered at all.
    const named = Array.isArray(talents.download) ? talents.download : [];
    const tables = named.every((t) => TALENT_TABLES.includes(t)) ? named.slice() : [];
    const build = typeof talents.download_build === "string" && GAME_BUILD.test(talents.download_build) ? talents.download_build : null;
    if (tables.length && build && talentsView.params) {
      talentsView.download = tables;
      talentsView.build = build;
      byId("char-talents-fetch").hidden = false;
    }
  }

  async function fetchTalentTables() {
    if (talentsView.fetching || !talentsView.download.length || !talentsView.build || !talentsView.params) return;
    const seq = talentsView.seq;
    const tables = talentsView.download.slice();
    const build = talentsView.build;
    const params = Object.assign({}, talentsView.params);
    talentsView.fetching = true;
    byId("char-talents-fetch").disabled = true;
    talentsSay("Downloading the talent tables…");
    let failed = "";
    try {
      for (const table of tables) {
        const reply = await runJson(["db2", "fetch"], { table: table, build: build }, false, true);
        if (reply.error) {
          failed = shown(reply.error);
          break;
        }
      }
    } finally {
      talentsView.fetching = false;
    }
    if (seq !== talentsView.seq) return;
    if (failed) {
      byId("char-talents-fetch").disabled = false;
      talentsSay("The talent tables could not all be downloaded: " + failed);
      return;
    }
    talentsSay("Talent tables downloaded; reading the character again…");
    const reply = await runJson(["char", "gear"], params);
    if (seq !== talentsView.seq) return;
    const report = reply.data;
    if (reply.error || !report || typeof report !== "object") {
      byId("char-talents-fetch").disabled = false;
      talentsSay(reply.error ? shown(reply.error) : "wowlab char gear printed something this page does not know.");
      return;
    }
    drawTalents(report.talents, params);
  }

  byId("char-talents-fetch").addEventListener("click", () => fetchTalentTables());

  // ─── the Twink panel (M22-06) ───
  // Laid out from `char twink --json`, run only when the reader presses Show
  // the gaps or picks a bracket or a weight set: the first run of a game
  // version downloads its game tables. Every word about a slot, an item, a
  // gap or a note is the report's; this script ranks, scores and decides
  // nothing. Item names are game text: textContent only. The planner and
  // Wowhead links are static links of page.html, given an address only when
  // it passes `outsideAddress` for its own origin.

  // The panel's own line is not a live region: the tab's status line
  // (`charSay`) is its only one, and says when a run starts and ends.
  function twinkSay(text, isError) {
    const node = byId("char-twink-status");
    node.textContent = text;
    node.classList.toggle("error", Boolean(isError));
  }

  function twinkOption(select, value, text, picked) {
    const option = make("option", text);
    option.value = value;
    if (picked) option.selected = true;
    select.appendChild(option);
  }

  function hideLink(id, text) {
    const link = byId(id);
    link.removeAttribute("href");
    link.hidden = true;
    link.textContent = text;
    link.title = "";
  }

  function clearTwink() {
    twink.seq += 1;
    twink.params = null;
    twink.opened = null;
    byId("char-twink-panel").hidden = false;
    byId("char-twink-show").disabled = true;
    const bracket = byId("char-twink-bracket");
    bracket.replaceChildren();
    twinkOption(bracket, "", "The first at or above this level", true);
    const weights = byId("char-twink-weights");
    weights.replaceChildren();
    twinkOption(weights, "", "The class's first", true);
    bracket.value = "";
    weights.value = "";
    byId("char-twink").replaceChildren();
    byId("char-twink-notes").replaceChildren();
    hideLink("char-twink-planner", "Plan on ForeverTwinking");
    hideLink("char-twink-wowhead", "Open on Wowhead");
    twinkSay("", false);
    gapsDrawn(null);
  }

  async function loadTwink() {
    if (!twink.params) return;
    const seq = ++twink.seq;
    const params = Object.assign({}, twink.params);
    const bracket = byId("char-twink-bracket").value;
    if (/^[0-9]{1,4}$/.test(bracket)) params.bracket = Number(bracket);
    const weights = byId("char-twink-weights").value;
    if (/^[a-z][a-z0-9_]{0,47}$/.test(weights)) params.weights = weights;
    const working = "Scoring the gear for the bracket… (the first time for a game version, the game tables are downloaded)";
    twinkSay(working, false);
    charSay(working, false);
    const reply = await runJson(["char", "twink"], params);
    if (seq !== twink.seq) return;
    const report = reply.data;
    const panel = report && typeof report === "object" ? report.twink : null;
    if (reply.error || !panel || typeof panel !== "object" || !Array.isArray(panel.slots)) {
      byId("char-twink").replaceChildren();
      const why = reply.error ? shown(reply.error) : "wowlab char twink printed something this page does not know.";
      twinkSay(why, true);
      charSay(why, true);
      gapsDrawn(null);
      return;
    }
    drawTwink(panel);
    charSay("The twink gaps are shown in the Twink panel.", false);
  }

  function drawTwink(panel) {
    const bracket = byId("char-twink-bracket");
    bracket.replaceChildren();
    for (const cap of Array.isArray(panel.brackets) ? panel.brackets : []) {
      if (typeof cap === "number" && Number.isInteger(cap)) {
        twinkOption(bracket, String(cap), "Level " + cap, cap === panel.bracket);
      }
    }
    const weights = byId("char-twink-weights");
    weights.replaceChildren();
    for (const name of texts(panel.weight_sets)) {
      twinkOption(weights, name, visible(name), name === panel.weights_name);
    }
    // What was run is what the pickers show (a browser also selects it).
    bracket.value = typeof panel.bracket === "number" ? String(panel.bracket) : "";
    weights.value = typeof panel.weights_name === "string" ? panel.weights_name : "";
    const yours = panel.weights_source === "user" ? " (your twink.toml)" : "";
    twinkSay(visible(String(panel.words || "")) + yours, false);
    hideLink("char-twink-wowhead", "Open on Wowhead");
    twink.opened = null;
    const planner = outsideAddress(panel.planner, "forevertwinking");
    const link = byId("char-twink-planner");
    if (planner !== null) {
      pointLink(link, planner);
      link.title = "Opens ForeverTwinking's planner for this class, race and bracket in a new tab; wowlab sends nothing";
      link.hidden = false;
    } else {
      hideLink("char-twink-planner", "Plan on ForeverTwinking");
    }
    const list = make("ul");
    list.className = "twink-slots";
    // Each worn item's source shows only when QuestieDB was read; otherwise
    // the panel's note on sources says why once (M22-30).
    const sourced = panel.sources_read === true;
    for (const slot of objects(panel.slots)) list.appendChild(twinkSlot(slot, sourced));
    byId("char-twink").replaceChildren(list);
    const notes = byId("char-twink-notes");
    notes.replaceChildren();
    if (planner === null && typeof panel.planner_absent === "string") {
      notes.appendChild(make("li", "No planner link: " + visible(panel.planner_absent)));
    }
    for (const note of texts(panel.notes)) notes.appendChild(make("li", shown(note)));
    gapsDrawn(panel);
  }

  function twinkStats(stats) {
    const parts = objects(stats)
      .filter((s) => typeof s.amount === "number" && typeof s.name === "string")
      .map((s) => s.amount + " " + visible(s.name).split("_").join(" "));
    return parts.length ? parts.join(", ") : "no stats";
  }

  function twinkScore(value) {
    return typeof value === "number" && Number.isFinite(value) ? String(value) : "not scored";
  }

  function twinkSlot(slot, sourced) {
    const li = make("li");
    li.className = "twink-slot";
    const head = make("div");
    head.className = "twink-head";
    const name = make("span", slotLabel(slot));
    name.className = "gear-slot";
    const worn = slot.worn && typeof slot.worn === "object" ? slot.worn : null;
    let wornText = "Empty";
    if (worn) {
      wornText = "Worn: " + visible(String(worn.name)) + (worn.suffix && typeof worn.suffix.name === "string" && !String(worn.name).endsWith(worn.suffix.name) ? " " + visible(worn.suffix.name) : "");
      wornText += typeof worn.score === "number" ? " · score " + twinkScore(worn.score) : " · not scored: " + visible(String(worn.unscored || ""));
      if (worn.above_cap === true) wornText += " · above this bracket's level";
      // Where the worn item's stats came from (M22-23).
      if (worn.stats_from === "hotfix cache") wornText += " · stats from the hotfix cache";
    }
    const wornLine = make("span", wornText);
    wornLine.className = "twink-worn";
    const gap = make("span", visible(String(slot.gap_words || "")));
    gap.className = "twink-gap";
    head.append(name, wornLine, gap);
    li.appendChild(head);
    // Where the worn item comes from (M22-30), when the report says.
    if (sourced && worn && typeof worn.source === "string" && worn.source) {
      const from = make("p", "Worn item: " + visible(worn.source));
      from.className = "twink-from";
      li.appendChild(from);
    }
    const candidates = objects(slot.candidates);
    if (candidates.length) {
      const list = make("ol");
      list.className = "twink-cands";
      for (const candidate of candidates) list.appendChild(twinkCandidate(candidate));
      li.appendChild(list);
    }
    return li;
  }

  function twinkCandidate(c) {
    const li = make("li");
    li.className = "twink-cand";
    const main = make("div");
    main.className = "gear-main";
    const suffix = c.suffix && typeof c.suffix === "object" && typeof c.suffix.name === "string" ? " " + visible(c.suffix.name) : "";
    const label = visible(String(c.name)) + suffix;
    const button = make("button", label);
    button.type = "button";
    button.className = "gear-name";
    button.setAttribute("aria-expanded", "false");
    // A required level of 1 asks nothing more than 0 does (the CLI's words).
    const level = typeof c.required_level === "number" && c.required_level > 1 ? "requires level " + c.required_level : "no level required";
    const binds = c.binds_on_pickup === true ? " · binds when picked up" : "";
    const cached = c.stats_from === "hotfix cache" ? " · stats from the hotfix cache" : "";
    const facts = make("span", "score " + twinkScore(c.score) + " · " + level + binds + cached + (c.worn === true ? " · worn" : ""));
    facts.className = "twink-facts";
    main.append(withPicture(c.icon, "icon", button), facts);
    li.appendChild(main);
    const detail = make("div");
    detail.className = "gear-detail";
    detail.hidden = true;
    const list = make("dl");
    const fact = (term, value) => list.append(make("dt", term), make("dd", value));
    fact("Stats", twinkStats(c.stats));
    fact("Item level", typeof c.item_level === "number" ? String(c.item_level) : "not known");
    // Where its name, level and stats were read (M22-23).
    fact("Stats from", c.stats_from === "hotfix cache" ? "your game's hotfix cache (item rows the server has sent your game, at login or when it first showed the item)" : "the game tables wowlab downloads");
    if (c.two_hand === true) fact("Wielded", "with both hands, so it also takes the off hand");
    for (const other of objects(c.other_suffixes)) {
      fact("Also rolls", visible(String(other.name || "suffix " + other.id)) + ": score " + twinkScore(other.score) + " (" + twinkStats(other.stats) + ")");
    }
    // The report's words (M22-30): its quests, drops and vendors, or why none is known.
    fact("Where to get it", typeof c.source === "string" && c.source ? visible(c.source) : "not known");
    detail.appendChild(list);
    li.appendChild(detail);
    button.addEventListener("click", () => {
      const open = detail.hidden;
      // One candidate open at a time: the one the Wowhead link names.
      if (open && twink.opened && twink.opened.button !== button) {
        twink.opened.detail.hidden = true;
        twink.opened.button.setAttribute("aria-expanded", "false");
      }
      detail.hidden = !open;
      button.setAttribute("aria-expanded", open ? "true" : "false");
      twink.opened = open ? { button: button, detail: detail } : null;
      const address = open ? outsideAddress(c.wowhead, "wowhead") : null;
      if (address === null) {
        hideLink("char-twink-wowhead", "Open on Wowhead");
        return;
      }
      const link = byId("char-twink-wowhead");
      pointLink(link, address);
      link.textContent = "Open " + label + " on Wowhead";
      link.title = "Opens the item's Wowhead page in a new tab; wowlab sends nothing";
      link.hidden = false;
    });
    return li;
  }

  byId("char-twink-show").addEventListener("click", () => loadTwink());
  byId("char-twink-bracket").addEventListener("change", () => loadTwink());
  byId("char-twink-weights").addEventListener("change", () => loadTwink());

  // ─── the twink gaps on the paperdoll (M25-12) ───
  // Show the gaps also marks the paperdoll from the same `char twink --json`
  // run: each slot the report gives candidates is marked on its square by
  // its `verdict`: the gap's size where a candidate scores more (`better`,
  // the slot lit), "Top" where no candidate scores more under the weights
  // picked (`best`), "?" where the worn item is not scored (`not_scored`). Each mark
  // is a button that opens the side panel beside the gear: the slot's
  // candidates as the report ranks them, each with its icon, name, item
  // level, required level, score, and its score and stats against the worn
  // item under the weights picked (`score_gain`, `stat_changes`), where it
  // comes from and its Wowhead page; the bracket's planner link; and the
  // slots whose worn item is already the best. Every number and word is the
  // report's; this script compares nothing. Names and words are game text:
  // textContent only. The links are page.html's static links, given an
  // address only through `pointOutside` for their own site.
  const GAP_LINK_COUNT = 20;
  const gapLinks = [];
  for (let at = 0; at < GAP_LINK_COUNT; at += 1) gapLinks.push(byId("char-gaps-wowhead-" + at));
  const GAP_MARKS = {
    better: { cls: "gap-lit", mark: "gap-mark gap-mark-better" },
    best: { cls: "gap-best", mark: "gap-mark gap-mark-best" },
    not_scored: { cls: "gap-unknown", mark: "gap-mark gap-mark-unknown" },
  };

  function gapNumber(value) {
    return typeof value === "number" && Number.isFinite(value) ? value : null;
  }

  // A signed figure: "+4", "-2", "0".
  function gapSigned(value) {
    return value > 0 ? "+" + value : String(value);
  }

  // A new panel (or none): the marks follow it, and an open side panel shows
  // the same slot in it, or closes when the slot has nothing to show there.
  function gapsDrawn(panel) {
    gaps.panel = panel && typeof panel === "object" && Array.isArray(panel.slots) ? panel : null;
    markGaps();
    const open = gaps.open;
    if (open === null) return;
    const slot = gapSlot(open);
    if (slot && GAP_MARKS[slot.verdict]) drawGapSide(slot);
    else closeGaps(false);
  }

  function gapSlot(number) {
    if (!gaps.panel) return null;
    return objects(gaps.panel.slots).find((s) => s.slot === number) || null;
  }

  // Marks every paperdoll row the panel gives a verdict; the old marks go.
  function markGaps() {
    for (const old of gaps.marks) {
      old.mark.remove();
      old.row.classList.remove("gap-lit", "gap-best", "gap-unknown");
    }
    gaps.marks = [];
    if (!gaps.panel) return;
    for (const slot of objects(gaps.panel.slots)) {
      const kind = GAP_MARKS[slot.verdict];
      const row = gaps.rows.get(slot.slot);
      if (!kind || !row || !objects(slot.candidates).length) continue;
      const gap = gapNumber(slot.gap);
      let text = "?";
      if (slot.verdict === "best") text = "Top";
      else if (slot.verdict === "better" && gap !== null) text = "+" + gap;
      const mark = make("button", text);
      mark.type = "button";
      mark.className = kind.mark;
      mark.setAttribute("aria-expanded", gaps.open === slot.slot ? "true" : "false");
      mark.setAttribute("aria-label", slotLabel(slot) + ": " + visible(String(slot.gap_words || "")) + ". Show the items for this slot");
      mark.title = visible(String(slot.gap_words || ""));
      const number = slot.slot;
      mark.addEventListener("click", () => {
        if (gaps.open === number) closeGaps(true);
        else openGaps(number);
      });
      row.classList.add(kind.cls);
      row.appendChild(mark);
      gaps.marks.push({ row: row, mark: mark, slot: number });
    }
  }

  function openGaps(number) {
    const slot = gapSlot(number);
    if (!slot) return;
    gaps.open = number;
    drawGapSide(slot);
    byId("char-gaps-close").focus();
  }

  // Closes the side panel; `refocus` puts focus back on the slot's mark.
  function closeGaps(refocus) {
    const was = gaps.open;
    gaps.open = null;
    const side = byId("char-gaps");
    side.hidden = true;
    byId("char-gear-panel").classList.remove("gaps-open");
    byId("char-gaps-list").replaceChildren();
    for (const anchor of gapLinks) if (anchor) { hideOutside(anchor); anchor.textContent = ""; }
    hideOutside(byId("char-gaps-planner"));
    for (const m of gaps.marks) m.mark.setAttribute("aria-expanded", "false");
    const back = gaps.marks.find((m) => m.slot === was);
    if (refocus && back) back.mark.focus();
  }

  function drawGapSide(slot) {
    const panel = gaps.panel;
    const weights = typeof panel.weights_name === "string" && panel.weights_name ? visible(panel.weights_name) : "?";
    byId("char-gaps-title").textContent = "Items for this slot: " + slotLabel(slot) + " · level " + (typeof panel.bracket === "number" ? panel.bracket : "?") + " bracket · " + weights + " weights";
    const worn = slot.worn && typeof slot.worn === "object" ? slot.worn : null;
    let wornText = "Empty";
    if (worn) {
      wornText = "Worn: " + visible(String(worn.name));
      if (typeof worn.item_level === "number") wornText += " · item level " + worn.item_level;
      wornText += typeof worn.score === "number" ? " · score " + twinkScore(worn.score) : " · not scored: " + visible(String(worn.unscored || ""));
      if (worn.above_cap === true) wornText += " · above this bracket's level";
    }
    byId("char-gaps-worn").textContent = wornText;
    byId("char-gaps-verdict").textContent = visible(String(slot.gap_words || ""));
    const list = byId("char-gaps-list");
    list.replaceChildren();
    for (const anchor of gapLinks) if (anchor) { hideOutside(anchor); anchor.textContent = ""; }
    let next = 0;
    for (const c of objects(slot.candidates)) {
      const anchor = next < gapLinks.length ? gapLinks[next] : null;
      const linked = anchor !== null && pointOutside(anchor, c.wowhead, "wowhead");
      if (linked) next += 1;
      list.appendChild(gapCandidate(c, worn, linked ? anchor : null));
    }
    // The slots no candidate beats under these weights, from the same report.
    const best = objects(panel.slots).filter((s) => s.verdict === "best" && s.worn && typeof s.worn === "object");
    byId("char-gaps-best").textContent = best.length
      ? "No candidate scores higher under these weights: " + best.map((s) => slotLabel(s) + " (" + visible(String(s.worn.name)) + ")").join(", ")
      : "Every worn item has a candidate that scores higher under these weights, or is not scored.";
    const planner = byId("char-gaps-planner");
    if (pointOutside(planner, panel.planner, "forevertwinking")) {
      planner.title = "Opens ForeverTwinking's planner for this class, race and bracket in a new tab; wowlab sends nothing";
    }
    for (const m of gaps.marks) m.mark.setAttribute("aria-expanded", m.slot === slot.slot ? "true" : "false");
    byId("char-gear-panel").classList.add("gaps-open");
    byId("char-gaps").hidden = false;
  }

  function gapCandidate(c, worn, anchor) {
    const li = make("li");
    li.className = "gaps-cand";
    const suffix = c.suffix && typeof c.suffix === "object" && typeof c.suffix.name === "string" ? " " + visible(c.suffix.name) : "";
    const name = anchor || make("span");
    name.textContent = visible(String(c.name)) + suffix;
    name.className = anchor ? "gaps-name gaps-wowhead" : "gaps-name";
    if (anchor) name.title = "Opens the item's Wowhead page in a new tab; wowlab sends nothing";
    li.appendChild(withPicture(c.icon, "icon", name));
    const facts = [];
    facts.push(typeof c.item_level === "number" ? "item level " + c.item_level : "item level not known");
    // A required level of 1 asks nothing more than 0 does (the CLI's words).
    facts.push(typeof c.required_level === "number" && c.required_level > 1 ? "requires level " + c.required_level : "no level required");
    facts.push("score " + twinkScore(c.score));
    // A random suffix: the one scored is its best; which one drops is chance.
    if (suffix) {
      const others = objects(c.other_suffixes).length;
      const count = others === 1 ? " (1 other)" : others > 1 ? " (" + others + " others)" : "";
      facts.push("with its best suffix; which suffix drops is chance" + count);
    }
    const gain = gapNumber(c.score_gain);
    // What the gain is set against: nothing when the worn item needs a level
    // above the bracket's (the report counts it as nothing), else the worn item.
    let against = " in the empty slot";
    if (worn && worn.above_cap === true) against = " (the worn item counts as nothing in this bracket)";
    else if (worn) against = " against the worn item";
    if (gain !== null) facts.push(gapSigned(gain) + against);
    if (c.binds_on_pickup === true) facts.push("binds when picked up");
    if (c.worn === true) facts.push("worn");
    const line = make("p", facts.join(" · "));
    line.className = "gaps-facts";
    li.appendChild(line);
    const stats = make("ul");
    stats.className = "gaps-stats";
    if (!Array.isArray(c.stat_changes)) {
      stats.appendChild(make("li", "Not compared: the worn item is not scored"));
    } else {
      const changes = objects(c.stat_changes).filter((s) => typeof s.amount === "number" && typeof s.name === "string");
      if (!changes.length) stats.appendChild(make("li", "The same scored stats as the worn item (weapon damage and armour are not compared)"));
      for (const s of changes) {
        const worth = gapNumber(s.worth);
        const row = make("li", gapSigned(s.amount) + " " + visible(s.name).split("_").join(" ") + (worth !== null ? " (worth " + gapSigned(worth) + ")" : ""));
        row.className = s.amount > 0 ? "gaps-up" : "gaps-down";
        stats.appendChild(row);
      }
    }
    li.appendChild(stats);
    const from = make("p", "Where to get it: " + (typeof c.source === "string" && c.source ? visible(c.source) : "not known"));
    from.className = "gaps-from";
    li.appendChild(from);
    return li;
  }

  byId("char-gaps-close").addEventListener("click", () => closeGaps(true));
  byId("char-gaps").addEventListener("keydown", (ev) => {
    if (ev && ev.key === "Escape") closeGaps(true);
  });

  // ─── the Talents panel (M25-47) ───
  // Laid out from `wowlab talents char --json`, run only when the reader
  // presses Show the talents (no flag: nothing is downloaded) or Download
  // the talent tables (`fetch`: the talent tables wowlab's cache lacks, from
  // the game-data site). The tree is drawn from each talent's `pos_x` and
  // `pos_y` and the tree's edges, in the closed set of SVG elements and
  // attributes the history charts use, and hidden from screen readers:
  // every talent is also a button in the list under it, in the report's
  // order (tree, row, place), so the keyboard reaches each one. A talent
  // picked, by its button or its dot, shows its tip: its name, ranks,
  // entries and neighbours. A saved plan picked in Plan over it marks the
  // talents it ranks. Every word about a talent is the report's, as text
  // only (`visible`); this script decides nothing about the tree. Like the
  // Twink panel, it is hidden on a character kept only in a backup (no
  // command reads one from the game folder), and Show the talents is off
  // until a character is picked.
  // `plan`: the index in the report's `plans` of the plan laid over, or null.
  const talentTree = { seq: 0, report: null, picked: null, plan: null, buttons: new Map(), unsure: false };
  // A dot's radius and the margin around the tree, in the tables' units
  // (neighbouring talents sit 600 apart).
  const TALENT_DOT = 200;
  const TALENT_PAD = 400;

  function talentSay(text, isError) {
    const node = byId("char-talent-status");
    node.textContent = text;
    node.classList.toggle("error", Boolean(isError));
  }

  // What a report drew, emptied; the panel and its Show button stay as they are.
  function resetTalentView() {
    talentTree.seq += 1;
    talentTree.report = null;
    talentTree.picked = null;
    talentTree.plan = null;
    byId("char-talent-fetch").hidden = true;
    byId("char-talent-fetch").disabled = false;
    const select = byId("char-talent-plan");
    select.replaceChildren();
    select.disabled = true;
    for (const id of ["char-talent-loadout", "char-talent-tree", "char-talent-tip", "char-talent-nodes", "char-talent-notes"]) {
      byId(id).replaceChildren();
    }
    byId("char-talent-loadout").hidden = true;
    byId("char-talent-tip").hidden = true;
    talentSay("", false);
  }

  // Before a pick: the panel shown, Show the talents off until a listed
  // character is picked (`pickCharacter` turns it on; a kept page hides the panel).
  function clearTalentTree() {
    resetTalentView();
    byId("char-talent-panel").hidden = false;
    byId("char-talent-show").disabled = true;
  }

  // `fetch` only from the Download button, and only while it is shown.
  async function loadTalentTree(fetch) {
    if (!character.params || (fetch && byId("char-talent-fetch").hidden)) return;
    const seq = ++talentTree.seq;
    const params = Object.assign({}, character.params);
    if (fetch) params.fetch = true;
    const working = fetch ? "Downloading the talent tables and reading the talents…" : "Reading the talents…";
    talentSay(working, false);
    charSay(working, false);
    byId("char-talent-show").disabled = true;
    byId("char-talent-fetch").disabled = true;
    const reply = await runJson(["talents", "char"], params);
    if (seq !== talentTree.seq) return;
    byId("char-talent-show").disabled = false;
    byId("char-talent-fetch").disabled = false;
    const report = reply.data;
    if (reply.error || !report || typeof report !== "object" || !Array.isArray(report.remarks)) {
      const why = reply.error ? shown(reply.error) : "wowlab talents char printed something this page does not know.";
      talentSay(why, true);
      charSay(why, true);
      return;
    }
    drawTalentReport(report);
    charSay("The talents are shown in the Talents panel.", false);
  }

  // A whole number the report gives, else null.
  const talentInt = (v) => (typeof v === "number" && Number.isInteger(v) ? v : null);

  // The report's talents that can be drawn: a whole-number id and place.
  function talentNodes(report) {
    const tree = charObj(report && report.tree);
    return objects(tree.nodes).filter((n) => talentInt(n.id) !== null && talentInt(n.pos_x) !== null && talentInt(n.pos_y) !== null);
  }

  // A plan's ranks by talent: rank, the tables' maximum and chosen entry.
  function talentRanks(plan) {
    const out = new Map();
    for (const n of objects(plan && plan.nodes)) {
      const id = talentInt(n.node);
      const rank = talentInt(n.rank);
      if (id === null || rank === null) continue;
      out.set(id, { rank: rank, most: talentInt(n.max_ranks), entry: talentInt(n.entry) });
    }
    return out;
  }

  // The saved plan picked in Plan over it, or null.
  function talentOverlay() {
    if (!talentTree.report || talentTree.plan === null) return null;
    return objects(talentTree.report.plans)[talentTree.plan] || null;
  }

  // wowlab's own words in a talents report shown as the text output says
  // them: the spec's "[verify]" as "(not yet confirmed)", once a report
  // (`talentTree.unsure`), and left out after that.
  const TALENT_VERIFY = /[ \t]?\(?\*{0,2}\[verify\]\*{0,2}\)?/gi;
  function talentText(text) {
    return text.replace(TALENT_VERIFY, (found) => {
      if (talentTree.unsure) return "";
      talentTree.unsure = true;
      return (/^[ \t]/.test(found) ? " " : "") + "(not yet confirmed)";
    });
  }

  function talentName(node) {
    return typeof node.name === "string" && node.name ? visible(node.name) : "Talent " + node.id;
  }

  function drawTalentReport(report) {
    resetTalentView();
    talentTree.report = report;
    talentTree.unsure = false;
    const nodes = talentNodes(report);
    const missing = texts(report.tables_missing);
    const absent = typeof report.absent === "string" && report.absent;
    if (absent) {
      talentSay("No class talents: " + talentText(visible(report.absent)) + ".", false);
    } else if (!nodes.length && missing.length) {
      talentSay("The talent tree needs the game's talent tables, which are not downloaded yet.", false);
    } else if (!nodes.length) {
      talentSay("The talent tree is not drawn; the notes below say why.", false);
    } else {
      const label = typeof charObj(report.tree).label === "string" ? visible(report.tree.label) : "";
      talentSay("Talent " + label + ". Drawn from the game tables of build " + visible(String(report.build)) + ".", false);
    }
    // Any table missing, the names' included, can be downloaded.
    if (missing.length && !absent) byId("char-talent-fetch").hidden = false;
    drawTalentLoadout(report);
    const select = byId("char-talent-plan");
    const none = make("option", "None");
    none.value = "";
    none.selected = true;
    select.appendChild(none);
    objects(report.plans).forEach((plan, at) => {
      if (typeof plan.name !== "string" || !plan.name) return;
      const option = make("option", visible(plan.name));
      option.value = String(at);
      select.appendChild(option);
    });
    select.value = "";
    select.disabled = select.options.length < 2;
    drawTalentShapes();
    const notes = byId("char-talent-notes");
    drawTalentVerdict(notes, charObj(report.plan));
    for (const remark of texts(report.remarks)) notes.appendChild(make("li", talentText(shown(remark))));
    for (const bad of objects(report.damaged)) {
      notes.appendChild(make("li", "A saved plan file cannot be read: " + shown(String(bad.file)) + " (" + shown(String(bad.error)) + ")."));
    }
  }

  // The recorded talents checked against the tables: whether they refuse
  // them, then each reason and each note, in the report's words.
  function drawTalentVerdict(notes, plan) {
    if (typeof plan.refused !== "boolean") return;
    const refusals = objects(plan.refusals);
    const found = objects(plan.notes);
    const head = plan.refused
      ? "The game tables refuse the recorded talents (" + plural(refusals.length, "reason", "reasons") + ")."
      : "The game tables do not refuse the recorded talents" + (found.length ? " (" + plural(found.length, "note", "notes") + ")." : ".");
    const line = make("li", head);
    line.className = plan.refused ? "talent-verdict talent-refused" : "talent-verdict";
    notes.appendChild(line);
    // Each finding in the report's words. What a note leaves unconfirmed is
    // said once, in the report's remarks ("The tables do not confirm …").
    for (const item of [...refusals, ...found]) {
      if (typeof item.message === "string" && item.message) notes.appendChild(make("li", talentText(visible(item.message))));
    }
  }

  // The loadout string, to copy, and whether it holds the recorded ranks.
  function drawTalentLoadout(report) {
    const box = byId("char-talent-loadout");
    if (typeof report.loadout === "string" && report.loadout) {
      const line = make("p");
      line.className = "talent-loadout-line";
      const word = make("span", "Loadout string ");
      word.className = "talent-loadout-word";
      const code = make("code", visible(report.loadout));
      code.className = "talent-string";
      line.append(word, code, " ", copyButton(report.loadout, "Copy the loadout string"));
      box.appendChild(line);
      if (typeof report.loadout_words === "string" && report.loadout_words) {
        const check = make("p", talentText(visible(report.loadout_words)));
        const kind = report.loadout_check === "agrees" || report.loadout_check === "differs" ? report.loadout_check : "unread";
        check.className = "talent-check talent-check-" + kind;
        box.appendChild(check);
      }
      box.hidden = false;
    } else if (typeof report.loadout_absent === "string" && report.loadout_absent) {
      box.appendChild(make("p", "No loadout string: " + visible(report.loadout_absent) + "."));
      box.hidden = false;
    }
  }

  // The tree and the talent list, with the recorded ranks and the plan
  // picked over them; drawn again when the plan or the pick changes.
  function drawTalentShapes() {
    const report = talentTree.report;
    const box = byId("char-talent-tree");
    const list = byId("char-talent-nodes");
    box.replaceChildren();
    list.replaceChildren();
    talentTree.buttons = new Map();
    const nodes = talentNodes(report);
    if (!nodes.length) return;
    const held = talentRanks(report.plan);
    const overlay = talentOverlay();
    const planned = overlay ? talentRanks(overlay) : new Map();
    const xs = nodes.map((n) => n.pos_x);
    const ys = nodes.map((n) => n.pos_y);
    const left = Math.min(...xs) - TALENT_PAD;
    const top = Math.min(...ys) - TALENT_PAD;
    const width = Math.max(...xs) - Math.min(...xs) + 2 * TALENT_PAD;
    const height = Math.max(...ys) - Math.min(...ys) + 2 * TALENT_PAD;
    const chart = document.createElementNS(SVG_NS, "svg");
    chart.setAttribute("viewBox", left + " " + top + " " + width + " " + height);
    chart.setAttribute("aria-hidden", "true");
    chart.classList.add("talent-svg");
    const at = new Map(nodes.map((n) => [n.id, n]));
    const ranked = (id) => (held.get(id) || { rank: 0 }).rank > 0;
    for (const edge of objects(charObj(report.tree).edges)) {
      const from = at.get(talentInt(edge.left));
      const to = at.get(talentInt(edge.right));
      if (!from || !to) continue;
      const line = document.createElementNS(SVG_NS, "polyline");
      line.setAttribute("points", from.pos_x + "," + from.pos_y + " " + to.pos_x + "," + to.pos_y);
      line.classList.add("talent-edge");
      if (ranked(from.id) && ranked(to.id)) line.classList.add("talent-edge-on");
      chart.appendChild(line);
    }
    for (const node of nodes) {
      const mine = held.get(node.id) || { rank: 0, most: null, entry: null };
      const plan = planned.get(node.id) || { rank: 0 };
      const most = talentMost(node, mine);
      const dot = document.createElementNS(SVG_NS, "circle");
      dot.setAttribute("cx", String(node.pos_x));
      dot.setAttribute("cy", String(node.pos_y));
      dot.setAttribute("r", String(TALENT_DOT));
      dot.classList.add("talent-dot");
      if (mine.rank > 0) dot.classList.add(most !== null && mine.rank >= most ? "talent-full" : "talent-ranked");
      if (plan.rank > 0) dot.classList.add("talent-planned");
      if (overlay && plan.rank !== mine.rank) dot.classList.add("talent-differs");
      if (talentTree.picked === node.id) dot.classList.add("talent-picked");
      dot.addEventListener("click", () => pickTalent(node.id));
      chart.appendChild(dot);
      const label = document.createElementNS(SVG_NS, "text");
      label.setAttribute("x", String(node.pos_x));
      label.setAttribute("y", String(node.pos_y + 70));
      label.classList.add("talent-rank");
      label.textContent = overlay ? mine.rank + "→" + plan.rank : mine.rank + "/" + (most === null ? "?" : most);
      chart.appendChild(label);
      list.appendChild(talentButton(node, mine, overlay ? plan : null, most));
    }
    box.appendChild(chart);
  }

  // A talent's maximum in the game tables the report read (not the
  // client's): the plan check's for the chosen entry, or its one entry's.
  // A talent of several entries with none chosen (tiered, or a choice not
  // made) has no one maximum here: null.
  function talentMost(node, mine) {
    const entries = objects(node.entries);
    if (entries.length > 1 && (!mine || mine.entry === null || mine.entry === undefined)) return null;
    if (mine && mine.most !== null && mine.most !== undefined) return mine.most;
    return entries.length === 1 ? talentInt(entries[0].max_ranks) : null;
  }

  // "rank 4, maximum 5 in the tables": the maximum is the game tables'.
  function talentRankWords(rank, most) {
    return "rank " + rank + (most === null ? "" : ", maximum " + most + " in the tables");
  }

  function talentButton(node, mine, plan, most) {
    const li = make("li");
    li.className = "talent-item";
    const planWords = plan ? " · plan " + plan.rank : "";
    const button = make("button", talentName(node) + ": " + talentRankWords(mine.rank, most) + planWords);
    button.type = "button";
    button.className = "talent-node" + (mine.rank > 0 ? " talent-node-ranked" : "");
    button.setAttribute("aria-pressed", talentTree.picked === node.id ? "true" : "false");
    button.addEventListener("click", () => pickTalent(node.id, true));
    talentTree.buttons.set(node.id, button);
    li.appendChild(button);
    return li;
  }

  // `fromButton`: the talent's button keeps the focus once the list is
  // drawn again.
  function pickTalent(id, fromButton) {
    if (!talentNodes(talentTree.report).some((n) => n.id === id)) return;
    talentTree.picked = talentTree.picked === id ? null : id;
    drawTalentShapes();
    const again = talentTree.buttons.get(id);
    if (fromButton && again) again.focus();
    drawTalentTip();
  }

  // The tip of the talent picked: what the tables say it is, its ranks
  // (and the plan's, with one laid over) and its neighbours, by name. A
  // value the report does not give is left out.
  function drawTalentTip() {
    const tip = byId("char-talent-tip");
    tip.replaceChildren();
    const report = talentTree.report;
    const nodes = talentNodes(report);
    const node = nodes.find((n) => n.id === talentTree.picked);
    if (!node) {
      tip.hidden = true;
      return;
    }
    const byNode = new Map(nodes.map((n) => [n.id, n]));
    const named = (ids) => (Array.isArray(ids) ? ids : []).map((i) => (byNode.has(i) ? talentName(byNode.get(i)) : "talent " + i)).join(", ");
    const mine = talentRanks(report.plan).get(node.id) || { rank: 0, most: null, entry: null };
    const overlay = talentOverlay();
    const title = make("p", talentName(node));
    title.className = "talent-tip-name";
    tip.appendChild(title);
    const facts = make("dl");
    const fact = (term, value) => facts.append(make("dt", term), make("dd", value));
    fact("Recorded", talentRankWords(mine.rank, talentMost(node, mine)));
    if (overlay) {
      const plan = talentRanks(overlay).get(node.id) || { rank: 0 };
      fact("Plan " + visible(String(overlay.name)), "rank " + plan.rank);
    }
    for (const entry of objects(node.entries)) {
      const id = talentInt(entry.id);
      const parts = [typeof entry.name === "string" && entry.name ? visible(entry.name) : "unnamed"];
      if (talentInt(entry.spell_id)) parts.push("spell " + entry.spell_id);
      if (talentInt(entry.max_ranks) !== null) parts.push("up to rank " + entry.max_ranks);
      const chosen = id !== null && mine.entry === id ? " (chosen)" : "";
      fact(id === null ? "Entry" : "Entry " + id, parts.join(", ") + chosen);
    }
    const where = [];
    if (typeof node.classic === "string" && node.classic) where.push("the " + visible(node.classic) + " tree");
    if (talentInt(node.row) !== null) where.push("row " + node.row);
    if (where.length) fact("Where", where.join(", "));
    if (Array.isArray(node.after) && node.after.length) fact("After", named(node.after));
    if (Array.isArray(node.before) && node.before.length) fact("Opens", named(node.before));
    tip.appendChild(facts);
    tip.hidden = false;
  }

  byId("char-talent-show").addEventListener("click", () => loadTalentTree(false));
  byId("char-talent-fetch").addEventListener("click", () => loadTalentTree(true));
  byId("char-talent-plan").addEventListener("change", () => {
    const value = byId("char-talent-plan").value;
    const plans = objects(talentTree.report && talentTree.report.plans);
    talentTree.plan = /^[0-9]{1,4}$/.test(value) && Number(value) < plans.length ? Number(value) : null;
    drawTalentShapes();
    drawTalentTip();
    const overlay = talentOverlay();
    if (!overlay) return;
    const verdict = overlay.refused === true ? "the tables refuse it" : "the tables do not refuse it";
    const spent = talentInt(overlay.spent);
    talentSay("Plan " + visible(String(overlay.name)) + ": " + (spent === null ? "?" : spent) + " points spent; " + verdict + ". A number pair on a talent is its recorded rank, then the plan's.", false);
  });

  // ─── the Codex (M25-39) ───
  // A printable book of the picked character, its own page over the rest:
  // the banner and portrait, the gear as a paperdoll, the professions, the
  // talents, a journal of the Timeline's milestones and the notable fights,
  // and the PvP record. Every fact is a report's: `char gear` (read with the
  // pick), the card row's professions, `char history` (the Timeline's
  // report, its milestones in the Timeline's own words), `talents char`
  // (the Talents panel's report, else one run of it, never with `fetch`)
  // and `char pvp`, which reads wowlab's crew database without a sync. One
  // run at a time; a later pick or a close drops a late reply. Text goes in
  // through textContent only. Print or save as PDF hands the page to the
  // browser's own print; the style sheet's print rules show the book alone.
  const codex = { seq: 0 };
  const CODEX_BOXES = ["codex-mark", "codex-line", "codex-gear", "codex-profs", "codex-talents", "codex-journal", "codex-pvp", "codex-foot"];
  const CODEX_KINDS = { bg: "Battlegrounds", arena: "Arena matches", shuffle: "Solo shuffles" };

  function codexSay(text, isError) {
    const node = byId("codex-status");
    node.textContent = text;
    node.classList.toggle("error", Boolean(isError));
  }

  // Before a pick, and when the pick changes: the book emptied and closed,
  // its button hidden until a character is picked.
  function clearCodex() {
    codex.seq += 1;
    for (const id of CODEX_BOXES) byId(id).replaceChildren();
    byId("codex-title").textContent = "Codex";
    byId("codex-banner").className = "codex-banner";
    byId("codex-print").disabled = true;
    codexSay("", false);
    byId("codex-view").hidden = true;
    byId("char-codex-button").hidden = true;
  }

  function closeCodex() {
    codex.seq += 1;
    byId("codex-view").hidden = true;
    byId("codex-print").disabled = true;
    const button = byId("char-codex-button");
    if (!button.hidden) button.focus();
  }

  // The one line a part shows when it has nothing else.
  function codexNone(box, text) {
    box.replaceChildren(charLine(text, "codex-none"));
  }

  // `report` when it is the picked character's (the same character folder,
  // account and flavor as the pick), else null.
  function codexOwn(report) {
    const params = character.params;
    if (!report || typeof report !== "object" || !params) return null;
    if (report.character !== params.character || report.account !== params.account) return null;
    if (params.flavor && report.flavor_folder !== params.flavor) return null;
    return report;
  }

  async function openCodex() {
    const entry = character.entry;
    const params = character.params;
    if (!entry || !params || character.kept || character.done !== character.seq) return;
    const seq = ++codex.seq;
    // The keybinds cheat sheet, if left open, is closed: the book prints alone.
    byId("kb-sheet").hidden = true;
    byId("kb-sheet-show").setAttribute("aria-expanded", "false");
    for (const id of CODEX_BOXES) byId(id).replaceChildren();
    byId("codex-print").disabled = true;
    byId("codex-view").hidden = false;
    codexBanner();
    codexGear();
    codexProfessions();
    codexSay("Reading the talents, the saves and the PvP record…", false);
    byId("codex-close").focus();
    let talents = codexOwn(talentTree.report);
    if (!talents) {
      const reply = await runJson(["talents", "char"], Object.assign({}, params));
      if (seq !== codex.seq) return;
      talents = !reply.error && reply.data && typeof reply.data === "object" ? reply.data : null;
      if (!talents) codexNone(byId("codex-talents"), reply.error ? shown(reply.error) : "wowlab talents char printed something this page does not know.");
    }
    if (talents) codexTalents(talents);
    let history = codexOwn(timeline.report);
    if (!history) {
      const reply = await runJson(["char", "history"], Object.assign({}, params), true);
      if (seq !== codex.seq) return;
      history = reply.data && Array.isArray(reply.data.rows) ? reply.data : null;
    }
    const reply = await runJson(["char", "pvp"], Object.assign({}, params));
    if (seq !== codex.seq) return;
    const pvp = !reply.error && reply.data && typeof reply.data === "object" ? reply.data : null;
    codexJournal(history, pvp);
    if (pvp) codexPvp(pvp);
    else codexNone(byId("codex-pvp"), reply.error ? shown(reply.error) : "wowlab char pvp printed something this page does not know.");
    byId("codex-foot").textContent =
      "Made by wowlab on " + localTime(Date.now() * 1e6).split(" ")[0] +
      ", from what the game saved at this character's logouts and what wowlab keeps of its fights.";
    byId("codex-print").disabled = false;
    codexSay("The codex is ready. Print or save as PDF prints the book alone.", false);
  }

  // The banner: the name, "Level 29 Race Class · game" and the class's
  // look, with the portrait the character page shows, else its mark's
  // picture, else the level in the frame.
  function codexBanner() {
    const entry = character.entry;
    const report = character.gear;
    const card = hubRowOf(entry);
    const row = report ? identityRow(report) : card || {};
    const look = classLook(row);
    byId("codex-banner").className = look ? "codex-banner " + look : "codex-banner";
    byId("codex-title").textContent = card ? cardName(card) : visible(entry.label);
    const level = hubNum(row.level);
    const flavor = charFlavor(entry);
    const kind = [level !== null ? "Level " + level : null, cardWho(row)].filter((x) => x).join(" ");
    byId("codex-line").textContent = [kind, flavor ? visible(gameWords(flavor)) : null].filter((x) => x).join(" · ");
    // The banner's own mark, drawn again through `artMark` (its one check
    // for each picture): the saved portrait, else the stored crest or class
    // icon, else the level in the frame.
    const box = make("span", level !== null ? String(level) : "?");
    byId("codex-mark").replaceChildren(box);
    const shownMark = art.markFor || { c: null, slot: "class_icon" };
    artMark(box, shownMark.c, shownMark.slot);
  }

  // The gear as the character sheet lays it out (the paperdoll's columns,
  // then any other slot): each slot's icon, its name, the item in its
  // quality's colour on screen, the quality in words and the item level.
  function codexGear() {
    const box = byId("codex-gear");
    const report = character.gear;
    if (!report || !Array.isArray(report.slots)) {
      codexNone(box, "The gear could not be read; the character page says why.");
      return;
    }
    const icons = slotIcons(report.item_icons);
    const bySlot = new Map();
    for (const slot of objects(report.slots)) if (typeof slot.slot === "number") bySlot.set(slot.slot, { slot: slot, filled: true });
    for (const slot of objects(report.empty_slots)) {
      if (typeof slot.slot === "number" && !bySlot.has(slot.slot)) bySlot.set(slot.slot, { slot: slot, filled: false });
    }
    const placed = new Set(GEAR_COLUMNS.flat());
    const rest = Array.from(bySlot.keys()).filter((n) => !placed.has(n)).sort((a, b) => a - b);
    const doll = make("div");
    doll.className = "codex-doll";
    GEAR_COLUMNS.forEach((numbers, at) => {
      const list = make("ul");
      list.className = "codex-col";
      for (const n of at === GEAR_COLUMNS.length - 1 ? numbers.concat(rest) : numbers) {
        const row = bySlot.get(n);
        if (row) list.appendChild(codexSlot(row.slot, row.filled, icons));
      }
      if (list.children.length) doll.appendChild(list);
    });
    box.replaceChildren(doll);
    const ilvl = hubNum(charObj(report.average).equipped);
    if (ilvl !== null) box.appendChild(charLine("Equipped item level " + ilvl.toFixed(1) + ", as the game gave it.", "codex-note"));
  }

  function codexSlot(slot, filled, icons) {
    const li = make("li");
    li.className = filled ? "codex-slot" : "codex-slot codex-slot-empty";
    li.appendChild(picture(filled ? icons.get(slot.slot) : null, "icon"));
    const words = make("div");
    words.className = "codex-slot-words";
    const where = make("span", slotLabel(slot));
    where.className = "codex-slot-name";
    words.appendChild(where);
    if (!filled) {
      words.appendChild(make("span", "Empty"));
    } else {
      const name = make("span", visible(String(slot.name)));
      const colour = colourClass(slot.colour);
      name.className = colour ? "item-name " + colour : "item-name";
      words.appendChild(name);
      const facts = [];
      if (typeof slot.quality === "string" && slot.quality) facts.push(visible(slot.quality));
      if (typeof slot.item_level === "number") facts.push("item level " + slot.item_level);
      if (facts.length) {
        const line = make("span", facts.join(" · "));
        line.className = "codex-slot-facts";
        words.appendChild(line);
      }
    }
    li.appendChild(words);
    return li;
  }

  // The professions of the card row, as the character page shows them.
  function codexProfessions() {
    const box = byId("codex-profs");
    const row = hubRowOf(character.entry);
    const list = row && Array.isArray(row.professions) ? objects(row.professions) : null;
    if (list === null) {
      codexNone(box, "Not recorded for this character.");
      return;
    }
    if (!list.length) {
      codexNone(box, "No professions yet.");
      return;
    }
    const chips = make("div");
    chips.className = "char-profs codex-profs";
    for (const p of list) chips.appendChild(cardProfession(p));
    box.replaceChildren(chips);
  }

  // The talents with a rank, by name, in the report's order, and the
  // loadout string; with none, the report's reason in its words. The
  // report's "[verify]" reads "(not yet confirmed)", once.
  function codexTalents(report) {
    const box = byId("codex-talents");
    box.replaceChildren();
    const unsure = talentTree.unsure;
    talentTree.unsure = false;
    try {
      if (typeof report.absent === "string" && report.absent) {
        codexNone(box, "No class talents: " + talentText(visible(report.absent)) + ".");
        return;
      }
      const label = typeof charObj(report.tree).label === "string" ? visible(report.tree.label) : "";
      if (label) box.appendChild(charLine(label, "codex-note"));
      const held = talentRanks(report.plan);
      const nodes = talentNodes(report).filter((n) => (held.get(n.id) || { rank: 0 }).rank > 0);
      if (nodes.length) {
        const list = make("ul");
        list.className = "codex-talents";
        for (const node of nodes) {
          const mine = held.get(node.id);
          const most = talentMost(node, mine);
          list.appendChild(make("li", talentName(node) + " " + mine.rank + (most === null ? "" : "/" + most)));
        }
        box.appendChild(list);
      } else if (texts(report.tables_missing).length) {
        box.appendChild(charLine("The talent names need the game's talent tables: Download the talent tables in the Talents panel, then open the codex again.", "codex-none"));
      } else {
        box.appendChild(charLine("No talent with a rank is recorded.", "codex-none"));
      }
      if (typeof report.loadout === "string" && report.loadout) {
        const line = make("p");
        line.className = "codex-loadout";
        const code = make("code", visible(report.loadout));
        code.className = "talent-string";
        line.append("Loadout string ", code);
        box.appendChild(line);
      }
    } finally {
      talentTree.unsure = unsure;
    }
  }

  // The journal, oldest first: the first save wowlab holds, each later
  // save's milestones as the Timeline words them (a save that changed
  // nothing is left out), and each notable fight `char pvp` gives, with its
  // first killing blow on record (`first_kill`, read over every notable
  // fight, not only the ones listed).
  function codexJournal(history, pvp) {
    const box = byId("codex-journal");
    const entries = [];
    const rows = history ? objects(history.rows).filter((r) => historyNum(r.saved_at_ns) !== null) : [];
    rows.forEach((row, at) => {
      if (at === 0) {
        const level = historyNum(row.level);
        const spec = historyNum(charObj(row.spec).id) !== null ? historySpec(row) : null;
        const text = "The first save wowlab holds" + (level !== null ? ", at level " + level : "") + (spec ? ", " + spec : "");
        entries.push({ ns: row.saved_at_ns, kind: "first", text: text });
        return;
      }
      const found = timelineMarks(row, rows[at - 1]);
      if (!found.marks.length) return;
      const names = found.items.slice(0, CHANGE_ITEMS).map((g) => visible(String(g.after.name)));
      const more = found.items.length > CHANGE_ITEMS ? " and " + (found.items.length - CHANGE_ITEMS) + " more" : "";
      const text = found.marks.map((m) => m[1]).join(" · ") + (names.length ? ": " + names.join(", ") + more : "");
      entries.push({ ns: row.saved_at_ns, kind: found.marks[0][0], text: text });
    });
    const fights = pvp ? objects(pvp.fights).filter((f) => typeof f.at === "number" && typeof f.words === "string") : [];
    // The first kill on record is the report's, read over every notable
    // fight: it marks the listed fight it is, else it is a line of its own.
    const first = pvp && pvp.first_kill && typeof pvp.first_kill === "object" ? pvp.first_kill : null;
    const firstOk = Boolean(first && typeof first.at === "number" && typeof first.foe === "string");
    const firstListed = firstOk
      ? fights.find((f) => f.at === first.at && Array.isArray(f.your_kills) && f.your_kills.includes(first.foe)) || null
      : null;
    for (const f of fights) {
      const lead = f === firstListed ? "First killing blow on record. " : "";
      entries.push({ ns: f.at * 1e9, kind: "fight", text: lead + visible(f.words) });
    }
    if (firstOk && !firstListed) {
      const where = typeof first.zone === "string" && first.zone ? visible(first.zone) : "a zone not recorded";
      entries.push({ ns: first.at * 1e9, kind: "fight", text: "First killing blow on record: in " + where + ", you killed " + visible(first.foe) });
    }
    entries.sort((a, b) => a.ns - b.ns);
    if (!entries.length) {
      codexNone(box, history ? "No milestone yet: the journal fills as your backups keep saves of this character." : "The saves could not be read; the character page says why.");
      return;
    }
    const list = make("ol");
    list.className = "codex-journal";
    for (const e of entries) {
      const li = make("li");
      li.className = "codex-entry codex-" + e.kind;
      const when = make("span", (playedDay(e.ns) || "Time unknown") + ": ");
      when.className = "codex-when";
      li.append(when, make("span", e.text));
      list.appendChild(li);
    }
    box.replaceChildren(list);
  }

  // The PvP record: the game account's matches by kind, then this
  // character's own fights, each a figure the report gives.
  function codexPvp(report) {
    const box = byId("codex-pvp");
    box.replaceChildren();
    if (report.database !== "read") {
      codexNone(box, "No PvP record: " + visible(String(report.database_words || "the crew database could not be read")) + ".");
      return;
    }
    const facts = make("dl");
    facts.className = "codex-facts";
    const fact = (term, value) => facts.append(make("dt", term), make("dd", value));
    const tallies = objects(report.matches).filter((t) => Object.prototype.hasOwnProperty.call(CODEX_KINDS, t.kind) && typeof t.played === "number");
    for (const t of tallies) {
      if (t.kind === "shuffle") {
        fact(CODEX_KINDS[t.kind], t.played + " played");
        continue;
      }
      const parts = [t.played + " played", t.won + " won", t.lost + " lost"];
      if (t.no_winner) parts.push(t.no_winner + " with no winner recorded");
      fact(CODEX_KINDS[t.kind], parts.join(" · "));
    }
    if (!tallies.length) fact("Battlegrounds and arenas", "none kept");
    if (typeof report.world_encounters === "number") {
      fact("In the open world", plural(report.world_encounters, "encounter", "encounters") + " · " +
        plural(report.world_kills, "killing blow", "killing blows") + " · " + plural(report.world_deaths, "death", "deaths"));
      fact("In battlegrounds, from combat logs", plural(report.battleground_kills, "killing blow", "killing blows") + " · " +
        plural(report.battleground_deaths, "death", "deaths"));
    }
    box.appendChild(facts);
    box.appendChild(charLine("Battlegrounds and arenas are the game account's, every character's: the crew book does not say which character played.", "codex-note"));
    if (typeof report.character_absent === "string" && report.character_absent) {
      box.appendChild(charLine("This character's own fights: not known: " + visible(report.character_absent) + ".", "codex-note"));
    }
  }

  byId("char-codex-button").addEventListener("click", () => openCodex());
  byId("codex-close").addEventListener("click", () => closeCodex());
  byId("codex-print").addEventListener("click", () => {
    if (typeof window.print === "function") window.print();
  });

  // ─── the Spells panel (M25-31) ───
  // Laid out from `wowlab char spells --json`, run only when the reader
  // presses Show the spells (nothing is downloaded: an icon shows only when
  // the game tables for this version are already in wowlab's cache). Each
  // spellbook tab is a list, and each spell a row: its icon in a box of
  // fixed size (`picture`), its name, on its Wowhead page when the report
  // gives one (in one of page.html's static links, handed out in the order
  // the rows are drawn, and only for an address `outsideAddress` passes for
  // Wowhead; else plain text), the client's subtext (a rank such as Rank 2,
  // or a label such as Racial or Passive) and the keys that reach it, or a
  // macro that may cast it, or that none does. A hidden or guild tab and an
  // off-spec spell are marked. "No key only" keeps the rows the report's
  // `no_key` names. The report's notes are listed under the panel, the
  // first of them what the record cannot show when it applies. Every word about a spell is the report's, as
  // text only (`visible`); this script decides nothing about the spellbook.
  // Like the Talents panel, it is hidden on a character kept only in a
  // backup, and Show the spells is off until a character is picked.
  const SPELL_LINK_COUNT = 300;
  const spellLinks = [];
  for (let at = 0; at < SPELL_LINK_COUNT; at += 1) spellLinks.push(byId("char-spells-wowhead-" + at));
  const spellBook = { seq: 0, report: null };

  function spellSay(text, isError) {
    const node = byId("char-spells-status");
    node.textContent = text;
    node.classList.toggle("error", Boolean(isError));
  }

  // Every static link of the panel hidden, with no address and no words.
  function hideSpellLinks() {
    for (const spellAnchor of spellLinks) {
      if (!spellAnchor) continue;
      hideOutside(spellAnchor);
      spellAnchor.textContent = "";
    }
  }

  function resetSpellView() {
    spellBook.seq += 1;
    spellBook.report = null;
    hideSpellLinks();
    byId("char-spells").replaceChildren();
    byId("char-spells-notes").replaceChildren();
    spellSay("", false);
  }

  // Before a pick: the panel shown, Show the spells off until a listed
  // character is picked (`pickCharacter` turns it on; a kept page hides the panel).
  function clearSpells() {
    resetSpellView();
    byId("char-spells-panel").hidden = false;
    byId("char-spells-show").disabled = true;
  }

  async function loadSpells() {
    if (!character.params) return;
    const seq = ++spellBook.seq;
    const params = Object.assign({}, character.params);
    spellSay("Reading the spellbook…", false);
    charSay("Reading the spellbook…", false);
    byId("char-spells-show").disabled = true;
    const reply = await runJson(["char", "spells"], params);
    if (seq !== spellBook.seq) return;
    byId("char-spells-show").disabled = false;
    const report = reply.data;
    if (reply.error || !report || typeof report !== "object" || !Array.isArray(report.spells)) {
      const why = reply.error ? shown(reply.error) : "wowlab char spells printed something this page does not know.";
      spellSay(why, true);
      charSay(why, true);
      return;
    }
    spellBook.report = report;
    drawSpells();
    charSay("The spellbook is shown in the Spells panel.", false);
  }

  const spellInt = (v) => (typeof v === "number" && Number.isInteger(v) ? v : null);
  const spellText = (v) => (typeof v === "string" && v ? visible(v) : null);

  // What the row says of a spell's keys, from the report's own fields.
  function spellKeys(s) {
    if (s.type === "FutureSpell") return "Not yet learned";
    if (s.type === "Flyout") return "A flyout";
    if (s.type === "PetAction") return "A pet action";
    if (s.passive === true) return "Passive";
    const keys = objects(s.keys).filter((k) => typeof k.key === "string" && k.key);
    if (keys.length) {
      const said = (k) => visible(k.key) + (k.direct === true ? " (bound straight to it)" : k.through_macro === true ? " (a macro)" : "");
      return "Keys: " + keys.map(said).join(", ");
    }
    if (s.rank_has_key === true) return "No key; another rank has one";
    // The report's `action_slots`, read by key: the text-only scan forbids
    // the property-access spelling of a form's action.
    const given = s["action_slots"];
    const slots = Array.isArray(given) ? given.filter((n) => spellInt(n) !== null) : [];
    if (s.on_unfollowed_page === true && slots.length) {
      return "On action slot " + slots.join(", ") + ", on a page shown by paging, a stance or a form; keys not followed";
    }
    const macros = objects(s.macro_keys).filter((k) => typeof k.key === "string" && k.key && typeof k.macro === "string");
    if (macros.length) {
      return "No key of its own; may be cast by a macro on " + macros.map((k) => visible(k.key) + " (" + visible(k.macro) + ")").join(", ");
    }
    if (slots.length) return "On action slot " + slots.join(", ") + ", no key";
    return "No key";
  }

  // A row's key words, with "off-spec" after them for an off-spec spell.
  function spellState(s) {
    return spellKeys(s) + (s.off_spec === true ? "; off-spec" : "");
  }

  // One spell's row: `pool.next` is the next static link (null when all
  // are drawn), and `pool.used()` moves past it once it is pointed.
  function spellRow(s, pool) {
    const li = make("li");
    li.className = "spell-row";
    if (s.passive === true || s.type === "FutureSpell") li.classList.add("spell-quiet");
    const name = spellText(s.name) || "Spellbook item " + s.slot;
    const link = s.link && typeof s.link === "object" ? s.link : null;
    const spellAnchor = link && typeof link.url === "string" ? pool.next() : null;
    let label = null;
    if (spellAnchor && pointOutside(spellAnchor, link.url, "wowhead")) {
      pool.used();
      spellAnchor.textContent = name;
      spellAnchor.title = "Wowhead: this spell's page, in a new tab";
      label = spellAnchor;
    } else {
      label = make("span", name);
      label.className = "spell-name";
      if (link && typeof link.why === "string" && link.why) label.title = "No Wowhead link: " + visible(link.why);
    }
    const words = make("div");
    words.className = "spell-words";
    words.appendChild(label);
    const sub = spellText(s.subtext);
    if (sub) {
      const subtext = make("span", sub);
      subtext.className = "spell-subtext";
      words.appendChild(subtext);
    }
    const keys = make("span", spellState(s));
    keys.className = "spell-keys";
    words.appendChild(keys);
    li.append(picture(s.icon, "icon"), words);
    return li;
  }

  // A tab's heading: its number (the record keeps no tab name), and
  // whether the record marks it hidden or a guild tab.
  function spellTabWords(report, tab) {
    const line = objects(report.skill_lines).find((l) => l.index === tab) || {};
    const marks = [];
    if (line.hidden === true) marks.push("hidden");
    if (line.guild === true) marks.push("guild");
    return "Tab " + tab + (marks.length ? " (" + marks.join(", ") + ")" : "");
  }

  function drawSpells() {
    const report = spellBook.report;
    const box = byId("char-spells");
    box.replaceChildren();
    byId("char-spells-notes").replaceChildren();
    hideSpellLinks();
    if (!report) return;
    const absent = spellText(report.absent);
    if (absent) {
      spellSay("No spellbook: " + absent + ".", false);
      return;
    }
    const onlyNoKey = byId("char-spells-nokey").checked === true;
    const noKey = new Set(Array.isArray(report.no_key) ? report.no_key.filter((n) => spellInt(n) !== null) : []);
    const spells = objects(report.spells).filter((s) => spellInt(s.slot) !== null && spellInt(s.skill_line) !== null);
    const kept = spells.filter((s) => !onlyNoKey || noKey.has(s.slot));
    let at = 0;
    const pool = {
      next: () => (at < spellLinks.length && spellLinks[at] ? spellLinks[at] : null),
      used: () => {
        at += 1;
      },
    };
    const tabs = [];
    for (const s of kept) if (!tabs.includes(s.skill_line)) tabs.push(s.skill_line);
    for (const tab of tabs) {
      const part = make("section");
      part.className = "spell-tab";
      part.appendChild(make("h4", spellTabWords(report, tab)));
      const list = make("ul");
      list.className = "spell-list";
      for (const s of kept) if (s.skill_line === tab) list.appendChild(spellRow(s, pool));
      part.appendChild(list);
      box.appendChild(part);
    }
    const said = [spells.length + (spells.length === 1 ? " item" : " items") + " in the spellbook"];
    const keysAbsent = spellText(report.keys_absent);
    if (keysAbsent) said.push("keys not placed: " + keysAbsent);
    else {
      said.push(noKey.size + (noKey.size === 1 ? " active spell has" : " active spells have") + " no key");
      const via = Array.isArray(report.may_be_via_macro) ? report.may_be_via_macro.filter((n) => spellInt(n) !== null).length : 0;
      if (via) said.push(via + " more may be cast by a macro only");
    }
    if (onlyNoKey && !kept.length) said.push("none to show");
    spellSay(said.join("; ") + ".", false);
    const notes = byId("char-spells-notes");
    for (const why of [...texts(report.notes), report.incomplete, report.no_key_caveat, report.icons_absent]) {
      const text = spellText(why);
      if (text) notes.appendChild(make("li", text));
    }
  }

  byId("char-spells-show").addEventListener("click", () => loadSpells());
  byId("char-spells-nokey").addEventListener("change", () => drawSpells());

  // ─── the keys and macros panels (M14-09, §16.3) ───
  // Laid out from `char binds --json` and `char macros --json`. A key's
  // words (`does`, `agreement`, `note`, a slot's `page_note`), a macro's
  // placement `reason`, a finding's `detail` and every note are the
  // report's; this script decides nothing about a key or a macro. Macro
  // bodies, macro names and spell names are player text: textContent only,
  // control characters shown as codes, and a `|c` escape or a tag in them is
  // only text.

  function texts(value) {
    return (Array.isArray(value) ? value : []).filter((n) => typeof n === "string");
  }

  function objects(value) {
    return (Array.isArray(value) ? value : []).filter((n) => n && typeof n === "object");
  }

  function plural(n, one, many) {
    return typeof n === "number" ? count(n, one, many) : "? " + many;
  }

  // Where a panel's data came from: the record and each file, each with the
  // file's time, as the CLI's text names them.
  function recordFact(list, report) {
    let value;
    if (typeof report.record_file !== "string") {
      value = "none" + (typeof report.record_error === "string" ? " (" + shown(report.record_error) + ")" : "");
    } else if (typeof report.record_error === "string") {
      value = shown(report.record_file) + " not read (" + shown(report.record_error) + ")";
    } else {
      value =
        shown(report.record_file) + " (schema " + numberWords(report.record_schema) + "), written " +
        localTime(report.record_mtime_ns) + " (the file's modification time)";
    }
    charFact(list, "Record", value);
  }

  function scopeLabel(scope, what) {
    const word = typeof scope === "string" ? visible(scope) : "?";
    return word.charAt(0).toUpperCase() + word.slice(1) + " " + what;
  }

  function bindingsFacts(list, files, withCounts) {
    for (const file of objects(files)) {
      const label = scopeLabel(file.scope, "bindings");
      const note = typeof file.note === "string" && file.note ? " " + shown(file.note) : "";
      if (typeof file.path !== "string") {
        charFact(list, label, "no bindings-cache.wtf" + note);
        continue;
      }
      let value = shown(file.path);
      if (withCounts) {
        value += " (" + plural(file.bind_lines, "bind line", "bind lines");
        if (typeof file.unknown_lines === "number" && file.unknown_lines) {
          value += "; " + plural(file.unknown_lines, "other line", "other lines") + ", kept";
        }
        value += ")";
      }
      charFact(list, label, value + ", written " + localTime(file.mtime_ns) + note);
    }
  }

  function charSources(report, withMacros) {
    const list = make("dl");
    list.className = "char-facts char-sources";
    recordFact(list, report);
    if (withMacros) {
      for (const file of objects(report.files)) {
        const label = scopeLabel(file.scope, "macros");
        if (typeof file.path !== "string") {
          charFact(list, label, "no macros-cache.txt");
          continue;
        }
        let value = plural(file.macros, "macro", "macros") + " in " + shown(file.path);
        if (typeof file.unknown_lines === "number" && file.unknown_lines) {
          value += ", " + plural(file.unknown_lines, "line", "lines") + " outside any macro not read";
        }
        charFact(list, label, value + ", written " + localTime(file.mtime_ns));
      }
      bindingsFacts(list, report.bindings_files, false);
    } else {
      bindingsFacts(list, report.files, true);
    }
    return list;
  }

  function charNotes(notes) {
    const list = make("ul");
    list.className = "char-notes";
    for (const note of texts(notes)) list.appendChild(make("li", shown(note)));
    return list;
  }

  function charLine(text, className) {
    const line = make("p", text);
    line.className = className;
    return line;
  }

  // "n keys." or "Showing k of n keys."
  function shownOf(kept, all, one, many) {
    const total = plural(all, one, many);
    return kept === all ? total + "." : "Showing " + kept + " of " + total + ".";
  }

  // ─── keys ───

  async function loadKeys(entry, params, seq) {
    const reply = await runJson(["char", "binds"], params);
    if (seq !== character.seq) return;
    const report = reply.data;
    if (reply.error || !report || !Array.isArray(report.keys) || !Array.isArray(report.unreached_slots)) {
      charError(byId("char-keys"), reply, "char binds");
      return;
    }
    character.binds = { report: report, rows: null, count: null, shared: new Set() };
    drawKeys(report);
  }

  function drawKeys(report) {
    const box = byId("char-keys");
    box.replaceChildren(charSources(report, false));
    if (typeof report.cannot_place === "string") {
      box.appendChild(charLine("Cannot place keys on action slots: " + shown(report.cannot_place), "char-cannot"));
    }
    if (typeof report.cannot_compare === "string") {
      box.appendChild(charLine("Cannot compare the files with the record: " + shown(report.cannot_compare), "char-cannot"));
    }
    const counted = charLine("", "char-count");
    const table = make("table");
    table.className = "char-table";
    const head = make("thead");
    const titles = make("tr");
    for (const title of ["Key", "Command", "Slot", "What it does", "Source"]) titles.appendChild(make("th", title));
    head.appendChild(titles);
    const rows = make("tbody");
    table.append(head, rows);
    box.append(counted, table, sharedNotes(report), drawUnreached(report));
    if (typeof report.left_out_note === "string") {
      // The record's two left-out counts in the report's own sentence.
      box.appendChild(charLine(report.left_out_note, "char-line"));
    }
    box.appendChild(charNotes(report.notes));
    character.binds.rows = rows;
    character.binds.count = counted;
    filterKeys();
    kbDraw();
  }

  // The rows the two filters keep: "Disagreements only" keeps the rows the
  // report marks `disagrees`; Find keeps the rows whose key, command, words
  // or sources hold the text, in any case.
  function keptKeys(report) {
    const needle = byId("char-keys-filter").value.trim().toLowerCase();
    const onlyDisagreeing = byId("char-keys-disagree").checked === true;
    return objects(report.keys).filter((row) => {
      if (onlyDisagreeing && row.disagrees !== true) return false;
      if (!needle) return true;
      const hay = [row.key, row.command, row.command_label, row.does, ...texts(row.sources)]
        .filter((s) => typeof s === "string")
        .join("\n")
        .toLowerCase();
      return hay.includes(needle);
    });
  }

  function filterKeys() {
    const drawn = character.binds;
    if (!drawn || !drawn.rows) return;
    const all = objects(drawn.report.keys);
    const kept = keptKeys(drawn.report);
    drawn.rows.replaceChildren();
    for (const row of kept) drawn.rows.appendChild(keyRow(row, drawn.shared));
    drawn.count.textContent = shownOf(kept.length, all.length, "key", "keys");
    if (!all.length) drawn.rows.appendChild(noKeyRow("No key in the files or the record."));
    else if (!kept.length) drawn.rows.appendChild(noKeyRow("No key matches the filters."));
  }

  function noKeyRow(text) {
    const tr = make("tr");
    const cell = make("td", text);
    cell.colSpan = 5;
    cell.className = "char-none";
    tr.appendChild(cell);
    return tr;
  }

  // A row note the report gives to more than one row that does not
  // disagree (on the capture, 128 rows "not in a bindings file: …"): said
  // once under the table with how many rows carry it, and kept in those
  // rows' tooltips. `character.binds.shared` holds them for `keyRow`.
  function sharedNotes(report) {
    const counts = new Map();
    for (const row of objects(report.keys)) {
      if (row.disagrees === true || typeof row.note !== "string" || !row.note) continue;
      counts.set(row.note, (counts.get(row.note) || 0) + 1);
    }
    const list = make("ul");
    list.className = "char-notes char-row-notes";
    for (const [note, n] of counts) {
      if (n < 2) continue;
      character.binds.shared.add(note);
      list.appendChild(make("li", "On " + count(n, "key", "keys") + ": " + shown(note)));
    }
    return list;
  }

  function keyRow(row, shared) {
    const tr = make("tr");
    tr.className = "key-row";
    if (row.disagrees === true) tr.classList.add("key-disagrees");
    const key = make("td", visible(String(row.key)));
    key.className = "key-key";
    const command = make("td", visible(String(row.command)));
    command.className = "key-command";
    // The game's own name for the command (M22-18), from the report; a
    // command the game's interface does not have (an addon's) is marked by
    // its class, and its `does` says so in the report's words.
    if (typeof row.command_label === "string") command.appendChild(make("small", visible(row.command_label)));
    if (row.client_command === false) tr.classList.add("key-not-client");
    const slot = make("td", typeof row.slot === "number" ? String(row.slot) : "-");
    slot.className = "key-slot";
    if (typeof row.page_note === "string") slot.title = visible(row.page_note);
    const does = make("td", visible(String(row.does)));
    does.className = "key-does";
    const source = make("td", texts(row.sources).map(visible).join(", "));
    source.className = "key-source";
    if (typeof row.agreement === "string") source.appendChild(make("small", visible(row.agreement)));
    if (row.disagrees === true) {
      const mark = make("strong", "disagrees");
      mark.className = "key-disagree-mark";
      source.appendChild(mark);
    }
    if (typeof row.note === "string" && row.note) {
      // A note is shown in its row, unless the same words are on several
      // rows that do not disagree: then they are said once under the table
      // (`sharedNotes`) and the row keeps them in its tooltip. A
      // disagreement's note names the other row, so it is always shown.
      if (row.disagrees !== true && shared.has(row.note)) source.title = visible(row.note);
      else source.appendChild(make("small", visible(row.note)));
    }
    tr.append(key, command, slot, does, source);
    return tr;
  }

  function drawUnreached(report) {
    const box = make("div");
    box.className = "char-unreached";
    if (typeof report.cannot_place === "string") return box;
    const slots = objects(report.unreached_slots);
    const groups = [
      ["Filled slots no key reaches on the page its bar shows by default", slots.filter((u) => u.unfollowed_page !== true)],
      ["Filled slots on main-bar pages that are not followed", slots.filter((u) => u.unfollowed_page === true)],
    ];
    groups.forEach(([title, list], at) => {
      if (at > 0 && !list.length) return;
      box.appendChild(make("h4", title + ": " + list.length));
      const items = make("ul");
      items.className = "char-slots";
      for (const u of list) {
        const where = typeof u.page_note === "string" ? " (" + visible(u.page_note) + ")" : "";
        items.appendChild(make("li", "slot " + numberWords(u.slot) + ": " + visible(String(u.does)) + where));
      }
      box.appendChild(items);
    });
    return box;
  }

  byId("char-keys-filter").addEventListener("input", () => filterKeys());
  byId("char-keys-disagree").addEventListener("change", () => filterKeys());

  // ─── macros ───

  async function loadMacros(entry, params, seq) {
    const reply = await runJson(["char", "macros"], params);
    if (seq !== character.seq) return;
    const report = reply.data;
    if (reply.error || !report || !Array.isArray(report.macros) || !Array.isArray(report.cannot_judge)) {
      charError(byId("char-macros"), reply, "char macros");
      return;
    }
    character.macros = { report: report, list: null, count: null };
    drawMacros(report);
  }

  function drawMacros(report) {
    const box = byId("char-macros");
    box.replaceChildren(charSources(report, true));
    const counted = charLine("", "char-count");
    const list = make("div");
    list.className = "macro-list";
    box.append(counted, list);
    const judged = objects(report.cannot_judge);
    box.appendChild(make("h4", "Cannot judge for any macro: " + judged.length));
    const items = make("ul");
    items.className = "char-slots";
    for (const c of judged) items.appendChild(make("li", visible(String(c.rule)) + ": " + shown(String(c.reason))));
    box.append(items, charNotes(report.notes));
    character.macros.list = list;
    character.macros.count = counted;
    filterMacros();
    byId("kb-macro-new").disabled = !character.params;
    kbDrawUnused(); // M25-44
  }

  // "Findings only" keeps the macros the checker found something in.
  function filterMacros() {
    const drawn = character.macros;
    if (!drawn || !drawn.list) return;
    const all = objects(drawn.report.macros);
    const onlyFindings = byId("char-macros-findings").checked === true;
    const kept = all.filter((m) => !onlyFindings || objects(m.findings).length > 0);
    drawn.list.replaceChildren();
    for (const m of kept) drawn.list.appendChild(macroCard(m, drawn.report.keys_incomplete));
    drawn.count.textContent = shownOf(kept.length, all.length, "macro", "macros");
    if (!all.length) drawn.list.appendChild(charLine("No macro in these files.", "char-none"));
    else if (!kept.length) drawn.list.appendChild(charLine("No macro here has a finding.", "char-none"));
  }

  function macroCard(m, keysIncomplete) {
    const card = make("article");
    card.className = "macro";
    const title = make("h4", visible(String(m.scope)) + " macro " + numberWords(m.position) + " ");
    const name = make("span", visible(String(m.name)));
    name.className = "macro-name";
    title.appendChild(name);
    card.appendChild(title);
    let facts =
      "id " + visible(String(m.id)) + ", icon " + visible(String(m.icon)) + ", line " + numberWords(m.line) +
      " of " + shown(String(m.file)) + ", " + plural(m.characters, "character", "characters") + ", " +
      plural(m.bytes, "byte", "bytes");
    if (m.complete === false) facts += " (the file ends before this macro's END)";
    card.appendChild(charLine(facts, "macro-facts"));
    // The body, one element a line, as text. A line a finding is about is
    // marked, with the finding's words as its tooltip (M22-18): body line k
    // is line `m.line + 1 + k` of the file.
    const lines = texts(m.body_lines);
    const flagged = new Map();
    for (const f of objects(m.findings)) {
      if (typeof f.line !== "number" || typeof m.line !== "number") continue;
      const at = f.line - m.line - 1;
      if (at < 0) continue;
      const said = visible(String(f.detail));
      flagged.set(at, flagged.has(at) ? flagged.get(at) + "\n" + said : said);
    }
    const body = make("div");
    body.className = "macro-body";
    lines.forEach((text, at) => {
      const one = make("code", visible(text));
      one.className = "macro-line";
      if (flagged.has(at)) {
        one.classList.add("macro-line-finding");
        one.title = flagged.get(at);
      }
      body.appendChild(one);
    });
    if (!lines.length) body.appendChild(charLine("no body lines", "char-none"));
    card.append(body, placementBox(m.placement, keysIncomplete), kbMacroButtons(m));
    const found = objects(m.findings);
    const judged = objects(m.cannot_judge);
    if (!found.length && !judged.length) {
      card.appendChild(charLine("No finding.", "macro-clean"));
      return card;
    }
    const list = make("ul");
    list.className = "macro-findings";
    for (const f of found) {
      const item = make("li", "finding " + visible(String(f.rule)) + " (line " + numberWords(f.line) + "): " + visible(String(f.detail)));
      item.className = "macro-finding";
      list.appendChild(item);
    }
    for (const c of judged) {
      const item = make("li", "cannot judge " + visible(String(c.rule)) + " (line " + numberWords(c.line) + "): " + visible(String(c.reason)));
      item.className = "macro-cannot";
      list.appendChild(item);
    }
    card.appendChild(list);
    return card;
  }

  // Where the macro may sit and the keys that reach each slot, as the
  // placement gives them: a slot's keys are the placement's own `keys`
  // whose `slot` is that slot, the way the CLI's text lists them.
  function placementBox(placement, keysIncomplete) {
    const box = make("div");
    box.className = "macro-placement";
    const p = placement && typeof placement === "object" ? placement : {};
    const status = visible(String(p.status));
    box.appendChild(charLine("Placement: " + status + ": " + visible(String(p.reason)), "macro-reason"));
    const keys = objects(p.keys);
    const slots = objects(p.slots);
    if (!slots.length) return box;
    const list = make("ul");
    list.className = "macro-slots";
    for (const s of slots) {
      const item = make("li", "may sit at slot " + numberWords(s.slot) + " (" + status + "): " + visible(String(s.page_note)));
      const under = make("ul");
      const reach = keys.filter((k) => k.slot === s.slot);
      if (!reach.length) {
        const among = typeof keysIncomplete === "string" ? ", among the keys read (" + shown(keysIncomplete) + ")" : "";
        under.appendChild(make("li", "no key reaches it on the page its bar shows by default" + among));
      }
      for (const k of reach) {
        const key = make("li", "key " + visible(String(k.key)) + " (" + visible(String(k.command)) + "; " + texts(k.sources).map(visible).join(", ") + ")");
        key.className = "macro-key";
        under.appendChild(key);
      }
      item.appendChild(under);
      list.appendChild(item);
    }
    box.appendChild(list);
    return box;
  }

  byId("char-macros-findings").addEventListener("change", () => filterMacros());

  // ─── Keybinds (M25-19, §16.5 F5) ───
  // Keybinds is a view of its own: the picked character's keys drawn on a
  // keyboard and the mouse, one layer at a time (no modifier, Shift, Ctrl,
  // Alt), each key coloured by what `char binds` says is on it; the keys a
  // drawing does not hold and the chords of more than one modifier are
  // listed under it. A click picks a key to bind, unbind or swap; the macro
  // panel edits, adds and removes macros with the 255-character count.
  //
  // Nothing is written by an edit. Each one is a line in Your changes; Check
  // and show the plan writes the lines as one proposal (the TOML `char
  // advise` names), checks it with `char proposal` as its TEXT argument, and
  // then runs `binds coach --proposal TEXT` (`macros fix --proposal TEXT`
  // when only macros change) as the confirm step's plan: Confirm is offered
  // only when the server minted a token for that plan, and the confirmed
  // run carries the plan's pin, which covers the proposal's own bytes. The
  // page never names a file (`--apply` is refused by the server).
  // 30,000 bytes keeps a proposal inside the server's 64 KiB body and a
  // Windows command line, as the Ask an assistant drop target does.
  const KB_MAX_BYTES = 30000;
  const KB_LIMIT = 255; // characters in a macro's text (`macros check`)
  const KB_LAYERS = [
    { id: "none", mod: "" },
    { id: "shift", mod: "SHIFT" },
    { id: "ctrl", mod: "CTRL" },
    { id: "alt", mod: "ALT" },
  ];
  // The drawing: groups of rows of [key name, what the cap says, width].
  // A null is a gap. The names are the ones the game writes in its
  // bindings file; a key it writes that is not drawn here is listed under
  // the map, never dropped.
  const KB_FKEYS = [["ESCAPE", "Esc"], null, ["F1"], ["F2"], ["F3"], ["F4"], null, ["F5"], ["F6"], ["F7"], ["F8"], null, ["F9"], ["F10"], ["F11"], ["F12"]];
  const KB_MAIN = [
    KB_FKEYS,
    [["`"], ["1"], ["2"], ["3"], ["4"], ["5"], ["6"], ["7"], ["8"], ["9"], ["0"], ["-"], ["="], ["BACKSPACE", "Backspace", "w2"]],
    [["TAB", "Tab", "w15"], ["Q"], ["W"], ["E"], ["R"], ["T"], ["Y"], ["U"], ["I"], ["O"], ["P"], ["["], ["]"], ["\\", "\\", "w15"]],
    [["CAPSLOCK", "Caps", "w2"], ["A"], ["S"], ["D"], ["F"], ["G"], ["H"], ["J"], ["K"], ["L"], [";"], ["'"], ["ENTER", "Enter", "w2"]],
    [["Z", "Z", "", "w25"], ["X"], ["C"], ["V"], ["B"], ["N"], ["M"], [","], ["."], ["/"]],
    [["SPACE", "Space", "w6", "w4"]],
  ];
  const KB_NAV = [
    [["PRINTSCREEN", "PrtSc"], ["SCROLLLOCK", "ScrLk"], ["PAUSE", "Pause"]],
    [["INSERT", "Ins"], ["HOME", "Home"], ["PAGEUP", "PgUp"]],
    [["DELETE", "Del"], ["END", "End"], ["PAGEDOWN", "PgDn"]],
    [null, ["UP", "Up"], null],
    [["LEFT", "Left"], ["DOWN", "Down"], ["RIGHT", "Right"]],
  ];
  const KB_PAD = [
    [["NUMLOCK", "Num"], ["NUMPADDIVIDE", "/"], ["NUMPADMULTIPLY", "*"], ["NUMPADMINUS", "-"]],
    [["NUMPAD7", "7"], ["NUMPAD8", "8"], ["NUMPAD9", "9"], ["NUMPADPLUS", "+"]],
    [["NUMPAD4", "4"], ["NUMPAD5", "5"], ["NUMPAD6", "6"]],
    [["NUMPAD1", "1"], ["NUMPAD2", "2"], ["NUMPAD3", "3"]],
    [["NUMPAD0", "0", "w2"], ["NUMPADDECIMAL", "."]],
  ];
  const KB_MOUSE = [
    [["BUTTON1", "Left button", "w2"], ["BUTTON3", "Middle button", "w2"], ["BUTTON2", "Right button", "w2"]],
    [["MOUSEWHEELUP", "Wheel up", "w2"], ["MOUSEWHEELDOWN", "Wheel down", "w2"]],
    [["BUTTON4", "Button 4", "w2"], ["BUTTON5", "Button 5", "w2"]],
  ];
  const KB_GROUPS = [
    { title: "Keyboard", rows: KB_MAIN, cls: "kb-main" },
    { title: "Arrows and editing keys", rows: KB_NAV, cls: "kb-nav" },
    { title: "Number pad", rows: KB_PAD, cls: "kb-pad" },
    { title: "Mouse", rows: KB_MOUSE, cls: "kb-mouse" },
  ];
  const KB_DRAWN = new Set();
  for (const group of KB_GROUPS) {
    for (const row of group.rows) for (const k of row) if (k) KB_DRAWN.add(k[0]);
  }
  // A key's kind picks its colour from this closed set; the words are said
  // too, so the colour is never the only sign.
  const KB_KIND_WORDS = {
    spell: "spell", macro: "macro", item: "item", slot: "other action button",
    game: "game command", addoncmd: "addon command", unbound: "cleared key", free: "nothing on it",
  };
  // The modifiers the game writes, in its order; an L or R form is its own.
  const KB_MODS = ["ALT", "LALT", "RALT", "CTRL", "LCTRL", "RCTRL", "SHIFT", "LSHIFT", "RSHIFT", "META", "LMETA", "RMETA"];

  const kb = {
    layer: "none",
    selected: null, // the full key name picked ("SHIFT-Q")
    swapFrom: null, // the key a swap started from, until the other is picked
    changes: [], // the edits, in order: {op, key, command} or {op, scope, id, name, body}
    rows: new Map(), // key name -> its rows of `char binds`
    commands: new Map(), // command -> the game's name for it, for the commands the record lists
    inUse: null, // "account" or "character": the bindings file the game loads; null when unknown
    editing: null, // the macro the editor holds
    pending: null, // the plan shown: {command, params, token}
    actSeq: 0, // bumped by every check, plan, confirm and clear
    // M25-44: the picked character's `binds coach` report, or why there is none.
    coach: null,
    coachError: null,
  };

  // A key's modifiers and the key under them: "CTRL-SHIFT-1" is
  // {mods: "CTRL-SHIFT", base: "1"}; "CTRL--" is {mods: "CTRL", base: "-"}.
  function kbSplit(key) {
    const mods = [];
    let rest = key;
    for (;;) {
      const at = rest.indexOf("-");
      if (at <= 0 || at === rest.length - 1) break;
      const mod = rest.slice(0, at);
      if (!KB_MODS.includes(mod)) break;
      mods.push(mod);
      rest = rest.slice(at + 1);
    }
    return { mods: mods.join("-"), base: rest };
  }

  function kbLayerMod() {
    const layer = KB_LAYERS.find((l) => l.id === kb.layer);
    return layer ? layer.mod : "";
  }

  function kbFull(base) {
    const mod = kbLayerMod();
    return mod ? mod + "-" + base : base;
  }

  // The row a key is drawn from: the line of the bindings file the game
  // loads for this character (`bindings_in_use`, from the record's binding
  // set: what a write changes); else one the files and the record agree
  // on; else the record's (the key as the game last had it, a default the
  // file does not write). The other file's line is never taken for this
  // character's. When the report cannot say which file is in use, the
  // record's row is drawn and the page says so (`kbDrawInUse`).
  function kbPrimary(key) {
    return kbPrimaryOf(kb.rows.get(key) || [], kb.inUse);
  }

  // The same rule for any character's rows (a copied layout, M25-44).
  function kbPrimaryOf(rows, inUse) {
    const own = inUse ? rows.find((r) => texts(r.sources).includes(inUse + " file")) : null;
    if (own) return own;
    const agreed = rows.find((r) => r.disagrees !== true);
    if (agreed && (!inUse || texts(agreed.sources).every((s) => s === "record" || s === inUse + " file"))) {
      return agreed;
    }
    return rows.find((r) => texts(r.sources).includes("record")) || (inUse ? null : rows[0] || null);
  }

  function kbKind(row) {
    if (!row) return "free";
    if (row.command === "NONE") return "unbound";
    const type = row.holds && typeof row.holds === "object" && typeof row.holds.type === "string" ? row.holds.type : "";
    if (type === "spell" || type === "macro" || type === "item") return type;
    if (typeof row.slot === "number") return "slot";
    if (row.client_command === false) return "addoncmd";
    return "game";
  }

  // What a key does, short: the spell or item, else the game's name for the
  // command without its category, else the command.
  function kbWhat(row) {
    if (!row) return "";
    if (row.command === "NONE") return "cleared key";
    const holds = row.holds && typeof row.holds === "object" ? row.holds : null;
    if (holds && typeof holds.name === "string" && holds.name) return visible(holds.name);
    if (holds && typeof holds.type === "string" && holds.type) {
      return visible(holds.type) + (typeof holds.id === "number" ? " " + holds.id : "");
    }
    if (typeof row.command_label === "string" && row.command_label) return visible(row.command_label.replace(/ \([^()]*\)$/, ""));
    return visible(String(row.command));
  }

  function kbCommandWords(command) {
    const label = kb.commands.get(command);
    return label ? visible(label) + " (" + visible(command) + ")" : visible(command);
  }

  function kbChangeOf(key) {
    return kb.changes.find((c) => c.key === key) || null;
  }

  // The command a key would hold with the changes so far; null for none.
  function kbEffective(key) {
    const change = kbChangeOf(key);
    if (change) return change.op === "bind" ? change.command : null;
    const row = kbPrimary(key);
    return row && row.command !== "NONE" ? row.command : null;
  }

  function kbChangeWords(c) {
    if (c.op === "bind") return "Bind " + visible(c.key) + " to " + kbCommandWords(c.command);
    if (c.op === "unbind") return "Unbind " + visible(c.key);
    const which = (c.scope === "account" ? "account" : "character") + " macro “" + visible(c.name) + "”";
    if (c.op === "macro set") return "Change the " + which;
    if (c.op === "macro add") return "Add a new " + which;
    return "Remove the " + which;
  }

  function clearKeybinds() {
    kb.selected = null;
    kb.swapFrom = null;
    kb.changes = [];
    kb.rows = new Map();
    kb.commands = new Map();
    kb.editing = null;
    kb.actSeq += 1;
    byId("kb-map").replaceChildren();
    byId("kb-other").replaceChildren();
    byId("kb-commands").replaceChildren();
    kb.inUse = null;
    kbClearExtras();
    kbDrawInUse(false);
    byId("kb-macro-edit").hidden = true;
    byId("kb-macro-new").disabled = true;
    kbClearPlan();
    kbActSay("", false);
    kbDrawChanges();
    kbDrawEdit();
  }

  // The Keybinds picker lists what the Character picker lists, and picking
  // in either picks for both (one pick, `pickCharacter`).
  function kbFillPicker() {
    const from = byId("char-picker");
    const picker = byId("kb-picker");
    picker.replaceChildren();
    for (const option of from.options) {
      const copy = make("option", option.textContent);
      copy.value = option.value;
      copy.disabled = option.disabled;
      if (option.title) copy.title = option.title;
      picker.appendChild(copy);
    }
    picker.disabled = from.disabled;
    const at = character.entry ? character.entries.indexOf(character.entry) : -1;
    if (at >= 0) picker.value = String(at);
  }

  function kbPicked(entry) {
    const at = character.entries.indexOf(entry);
    if (at >= 0) byId("kb-picker").value = String(at);
  }

  byId("kb-picker").addEventListener("change", () => {
    character.opening += 1;
    const at = byId("kb-picker").value;
    if (!/^[0-9]+$/.test(at)) return;
    const entry = character.entries[Number(at)];
    if (!readable(entry)) return;
    byId("char-picker").value = at;
    pickCharacter(entry);
  });

  // The map, the other keys and the command list, from the picked
  // character's `char binds` report; called whenever it is drawn.
  function kbDraw() {
    const report = character.binds && character.binds.report;
    kb.rows = new Map();
    kb.commands = new Map();
    const inUse = report ? report.bindings_in_use : null;
    kb.inUse = inUse === "account" || inUse === "character" ? inUse : null;
    kbDrawInUse(Boolean(report));
    const list = byId("kb-commands");
    list.replaceChildren();
    if (report) {
      for (const row of objects(report.keys)) {
        if (typeof row.key !== "string" || !row.key || typeof row.command !== "string") continue;
        if (!kb.rows.has(row.key)) kb.rows.set(row.key, []);
        kb.rows.get(row.key).push(row);
        // A bind may name only a command the lab-addon's record lists.
        if (row.command !== "NONE" && texts(row.sources).includes("record") && !kb.commands.has(row.command)) {
          kb.commands.set(row.command, typeof row.command_label === "string" ? row.command_label : "");
        }
      }
      for (const command of [...kb.commands.keys()].sort()) {
        const option = make("option", kb.commands.get(command) ? visible(kb.commands.get(command)) : visible(command));
        option.value = command;
        list.appendChild(option);
      }
    }
    kbFillCopy(Boolean(report));
    kbDrawMap();
  }

  // Which bindings file the keys come from, or that wowlab cannot tell; key
  // edits are offered only when it can (`binds coach` refuses them else).
  function kbDrawInUse(read) {
    const node = byId("kb-in-use");
    node.hidden = !read;
    node.classList.toggle("error", read && !kb.inUse);
    if (!read) node.textContent = "";
    else if (kb.inUse === "character") node.textContent = "Keys as this character's own bindings file has them, the file the game loads for it.";
    else if (kb.inUse === "account") node.textContent = "Keys as the account's bindings file has them, the file the game loads for this character.";
    else {
      node.textContent =
        "wowlab cannot tell whether this character uses its own key bindings or the account's, so keys are shown as the lab-addon last recorded them and cannot be changed here. Log in once on the character with the current lab-addon installed, log out, and open Keybinds again.";
    }
  }

  function kbDrawMap() {
    const box = byId("kb-map");
    const other = byId("kb-other");
    for (const layer of KB_LAYERS) {
      byId("kb-layer-" + layer.id).setAttribute("aria-pressed", layer.id === kb.layer ? "true" : "false");
    }
    if (!character.binds || !character.binds.report) {
      box.replaceChildren();
      other.replaceChildren();
      return;
    }
    const groups = KB_GROUPS.map((group) => {
      const part = make("div");
      part.className = "kb-group " + group.cls;
      part.appendChild(make("h4", group.title));
      for (const row of group.rows) {
        const line = make("div");
        line.className = "kb-row";
        for (const k of row) {
          if (!k) {
            const gap = make("span");
            gap.className = "kb-gap";
            line.appendChild(gap);
            continue;
          }
          line.appendChild(kbKey(kbFull(k[0]), k[1] || k[0], k[2] || "", k[3] || ""));
        }
        part.appendChild(line);
      }
      return part;
    });
    box.replaceChildren(...groups);
    // Keys of this layer the drawing does not hold, and every chord of more
    // than one modifier (or an L, R or META one), from the report and the
    // changes, so nothing bound is out of reach.
    const mod = kbLayerMod();
    const keys = new Set([...kb.rows.keys(), ...kb.changes.filter((c) => c.key).map((c) => c.key)]);
    const here = [];
    const chords = [];
    for (const key of [...keys].sort()) {
      const split = kbSplit(key);
      if (!KB_LAYERS.some((l) => l.mod === split.mods)) chords.push(key);
      else if (split.mods === mod && !KB_DRAWN.has(split.base)) here.push(key);
    }
    const parts = [];
    for (const [title, keyList] of [["Other keys on this layer", here], ["Keys with more than one modifier", chords]]) {
      if (!keyList.length) continue;
      const items = make("ul");
      items.className = "kb-other-list";
      for (const key of keyList) {
        const item = make("li");
        item.appendChild(kbKey(key, key, "", ""));
        items.appendChild(item);
      }
      parts.push(make("h4", title + ": " + keyList.length), items);
    }
    other.replaceChildren(...parts);
  }

  // One key's button: its cap and what is on it, coloured by its kind.
  function kbKey(key, cap, width, place) {
    const row = kbPrimary(key);
    const kind = kbKind(row);
    const change = kbChangeOf(key);
    const button = make("button");
    button.type = "button";
    button.className = "kb-key kb-" + kind;
    if (width) button.classList.add("kb-" + width);
    if (place) button.classList.add("kb-at-" + place);
    if (change) button.classList.add("kb-changed");
    button.dataset.key = key;
    const capText = make("span", visible(cap));
    capText.className = "kb-cap";
    let what = kbWhat(row);
    if (change) what = change.op === "bind" ? "→ " + kbCommandWords(change.command) : "→ unbound";
    const whatText = make("span", what);
    whatText.className = "kb-what";
    button.append(capText, whatText);
    const words = row ? KB_KIND_WORDS[kind] + ", " + kbWhat(row) : KB_KIND_WORDS.free;
    // M25-44: a key a finding of the coach names is marked, and says which.
    const flagged = kbFlagged().get(key);
    if (flagged) button.classList.add("kb-flagged");
    button.setAttribute("aria-label", visible(key) + ": " + words + (change ? "; your change: " + kbChangeWords(change) : "") +
      (flagged ? "; the coach: " + flagged.join(", ") : ""));
    button.setAttribute("aria-pressed", key === kb.selected ? "true" : "false");
    if (row && typeof row.does === "string") button.title = visible(row.does);
    button.addEventListener("click", () => kbPick(key));
    return button;
  }

  for (const layer of KB_LAYERS) {
    byId("kb-layer-" + layer.id).addEventListener("click", () => {
      kb.layer = layer.id;
      kbDrawMap();
    });
  }

  function kbPick(key) {
    if (kb.swapFrom !== null) {
      const from = kb.swapFrom;
      kb.swapFrom = null;
      if (from !== key) {
        kbSwap(from, key);
        kb.selected = key;
        kbChanged();
        return;
      }
    }
    kb.selected = key;
    kbDrawMap();
    kbDrawEdit();
    byId("kb-edit-title").focus();
  }

  function kbDrawEdit() {
    const box = byId("kb-edit");
    const key = kb.selected;
    box.hidden = key === null || !character.params;
    const swap = byId("kb-swap");
    swap.setAttribute("aria-pressed", kb.swapFrom !== null ? "true" : "false");
    swap.textContent = kb.swapFrom !== null ? "Now pick the other key (or press again to stop)" : "Swap with another key";
    if (key === null) return;
    byId("kb-edit-title").textContent = visible(key);
    const rows = kb.rows.get(key) || [];
    let now = rows.length
      ? "Now: " + rows.map((r) => kbWhat(r) + " (" + visible(String(r.command)) + ")").join("; ") + "."
      : "Now: nothing on this key.";
    const change = kbChangeOf(key);
    if (change) now += " Your change: " + kbChangeWords(change) + ".";
    byId("kb-edit-now").textContent = now;
    byId("kb-unbind").disabled = kbEffective(key) === null || !kb.inUse;
    byId("kb-bind").disabled = !kb.inUse;
    byId("kb-swap").disabled = !kb.inUse;
  }

  // Adds a key's change, in place of any earlier one for that key; a change
  // back to what the files say is no change.
  function kbSetKey(key, command) {
    kb.changes = kb.changes.filter((c) => c.key !== key);
    const row = kbPrimary(key);
    const was = row && row.command !== "NONE" ? row.command : null;
    if (command === was) return;
    kb.changes.push(command === null ? { op: "unbind", key: key } : { op: "bind", key: key, command: command });
  }

  function kbSwap(a, b) {
    const onA = kbEffective(a);
    const onB = kbEffective(b);
    if (onA === onB) {
      kbActSay(visible(a) + " and " + visible(b) + " already do the same: nothing to swap.", false);
      return;
    }
    kbSetKey(a, onB);
    kbSetKey(b, onA);
  }

  byId("kb-bind").addEventListener("click", () => {
    const key = kb.selected;
    const command = byId("kb-command").value.trim();
    if (key === null) return;
    if (!command) {
      kbActSay("Type or pick a command to bind " + visible(key) + " to.", true);
      return;
    }
    kbSetKey(key, command);
    byId("kb-command").value = "";
    kbChanged();
  });
  byId("kb-unbind").addEventListener("click", () => {
    if (kb.selected === null) return;
    kbSetKey(kb.selected, null);
    kbChanged();
  });
  byId("kb-swap").addEventListener("click", () => {
    if (kb.selected === null) return;
    kb.swapFrom = kb.swapFrom === null ? kb.selected : null;
    if (kb.swapFrom !== null) kbActSay("Pick the key to swap " + visible(kb.selected) + " with.", false);
    kbDrawEdit();
  });

  // ─── Keybinds: the macro panel ───

  function kbMacroChange(scope, id) {
    return kb.changes.find((c) => c.op && c.op.startsWith("macro") && c.scope === scope && c.id === id) || null;
  }

  // Edit and Remove under a macro's card, and the change made to it.
  function kbMacroButtons(m) {
    const box = make("div");
    box.className = "kb-macro-buttons";
    if (!character.params || typeof m.id !== "string" || (m.scope !== "account" && m.scope !== "character")) return box;
    const name = typeof m.name === "string" ? m.name : "";
    const change = kbMacroChange(m.scope, m.id);
    if (change) box.appendChild(charLine("Your change: " + kbChangeWords(change) + ".", "kb-macro-changed"));
    const edit = make("button", "Edit");
    edit.type = "button";
    edit.className = "copy";
    edit.addEventListener("click", () => {
      const body = change && change.op === "macro set" ? change.body : texts(m.body_lines).join("\n");
      kbMacroOpen({ op: "macro set", scope: m.scope, id: m.id, name: name, body: body, was: texts(m.body_lines).join("\n") });
    });
    const remove = make("button", "Remove");
    remove.type = "button";
    remove.className = "copy";
    remove.disabled = Boolean(change && change.op === "macro remove");
    remove.addEventListener("click", () => {
      kb.changes = kb.changes.filter((c) => c !== kbMacroChange(m.scope, m.id));
      kb.changes.push({ op: "macro remove", scope: m.scope, id: m.id, name: name });
      kbChanged();
    });
    box.append(edit, remove);
    return box;
  }

  function kbMacroOpen(editing) {
    kb.editing = editing;
    const adding = editing.op === "macro add";
    byId("kb-macro-edit").hidden = false;
    byId("kb-macro-edit-title").textContent = adding
      ? "New macro"
      : "Edit the " + (editing.scope === "account" ? "account" : "character") + " macro “" + visible(editing.name) + "”";
    byId("kb-macro-scope-box").hidden = !adding;
    byId("kb-macro-name-box").hidden = !adding;
    if (adding) {
      byId("kb-macro-scope").value = "character";
      byId("kb-macro-name").value = "";
    }
    byId("kb-macro-body").value = editing.body;
    kbCount();
    byId("kb-macro-edit-title").focus();
  }

  // UTF-8 bytes, as `macros check` counts them besides the characters.
  function kbBytes(text) {
    let n = 0;
    for (const ch of text) {
      const c = ch.codePointAt(0);
      n += c < 0x80 ? 1 : c < 0x800 ? 2 : c < 0x10000 ? 3 : 4;
    }
    return n;
  }

  // The count under the text: characters as `macros check` counts them
  // (code points of the lines joined by line feeds), and the bytes when
  // they pass the limit and the characters do not.
  function kbCount() {
    const body = byId("kb-macro-body").value;
    const chars = Array.from(body).length;
    const bytes = kbBytes(body);
    const node = byId("kb-macro-count");
    let text = chars + " of " + KB_LIMIT + " characters";
    if (chars > KB_LIMIT) text += ": " + (chars - KB_LIMIT) + " too many";
    else if (bytes > KB_LIMIT) text += " (" + bytes + " bytes: too long if the game counts bytes, not yet confirmed)";
    node.textContent = text;
    node.classList.toggle("error", chars > KB_LIMIT);
    const editing = kb.editing;
    const named = !editing || editing.op !== "macro add" || byId("kb-macro-name").value.trim() !== "";
    byId("kb-macro-save").disabled = chars > KB_LIMIT || !named;
  }

  byId("kb-macro-body").addEventListener("input", () => kbCount());
  byId("kb-macro-name").addEventListener("input", () => kbCount());
  byId("kb-macro-new").addEventListener("click", () => {
    if (!character.params) return;
    kbMacroOpen({ op: "macro add", scope: "character", id: null, name: "", body: "" });
  });
  byId("kb-macro-cancel").addEventListener("click", () => {
    kb.editing = null;
    byId("kb-macro-edit").hidden = true;
  });
  byId("kb-macro-save").addEventListener("click", () => {
    const editing = kb.editing;
    if (!editing) return;
    const body = byId("kb-macro-body").value;
    if (Array.from(body).length > KB_LIMIT) return;
    if (editing.op === "macro add") {
      const name = byId("kb-macro-name").value.trim();
      if (!name) return;
      const scope = byId("kb-macro-scope").value === "account" ? "account" : "character";
      kb.changes.push({ op: "macro add", scope: scope, name: name, body: body });
    } else {
      kb.changes = kb.changes.filter((c) => c !== kbMacroChange(editing.scope, editing.id));
      if (body !== editing.was) {
        kb.changes.push({ op: "macro set", scope: editing.scope, id: editing.id, name: editing.name, body: body });
      }
    }
    kb.editing = null;
    byId("kb-macro-edit").hidden = true;
    kbChanged();
  });

  // ─── Keybinds: your changes, the check, the plan and Confirm ───

  function kbActSay(text, isError) {
    const node = byId("kb-act-status");
    announce(node, text, Boolean(isError));
    node.classList.toggle("error", Boolean(isError));
  }

  function kbClearPlan() {
    kb.pending = null;
    byId("kb-reasons").replaceChildren();
    byId("kb-reasons").hidden = true;
    byId("kb-act-said").textContent = "";
    byId("kb-act-said").hidden = true;
    byId("kb-confirm-box").hidden = true;
    byId("kb-plan-box").hidden = true;
    byId("kb-plan-lines").textContent = "";
    byId("kb-plan-lines").hidden = true;
    byId("kb-confirm-note").textContent = "";
    const button = byId("kb-confirm");
    button.hidden = true;
    button.disabled = true;
    button.textContent = "Confirm";
  }

  // Any edit: the plan shown is for other changes now, so it goes.
  function kbChanged() {
    kb.actSeq += 1;
    kbClearPlan();
    kbActSay("", false);
    kbDrawChanges();
    kbDrawMap();
    kbDrawEdit();
    if (character.macros && character.macros.list) filterMacros();
    kbDrawFindings();
    kbDrawUnused();
  }

  function kbDrawChanges() {
    const list = byId("kb-changes");
    list.replaceChildren();
    kb.changes.forEach((change) => {
      const item = make("li");
      item.appendChild(make("span", kbChangeWords(change)));
      const drop = make("button", "Remove");
      drop.type = "button";
      drop.className = "copy";
      drop.setAttribute("aria-label", "Remove this change: " + kbChangeWords(change));
      drop.addEventListener("click", () => {
        kb.changes = kb.changes.filter((c) => c !== change);
        kbChanged();
      });
      item.appendChild(drop);
      list.appendChild(item);
    });
    const none = kb.changes.length === 0;
    byId("kb-changes-none").hidden = !none;
    byId("kb-review").disabled = none || !character.params;
    byId("kb-clear").disabled = none;
  }

  byId("kb-clear").addEventListener("click", () => {
    kb.changes = [];
    kbChanged();
  });

  // A TOML basic string: the text exactly, with the escapes TOML reads back.
  function kbToml(text) {
    let out = '"';
    for (const ch of String(text)) {
      const c = ch.codePointAt(0);
      if (ch === "\\") out += "\\\\";
      else if (ch === '"') out += '\\"';
      else if (ch === "\n") out += "\\n";
      else if (ch === "\t") out += "\\t";
      else if (c < 0x20 || c === 0x7f) out += "\\u" + c.toString(16).toUpperCase().padStart(4, "0");
      else out += ch;
    }
    return out + '"';
  }

  // The changes as one proposal for the picked character: its folder name,
  // then one [[change]] each, in the order they were made.
  function kbProposal() {
    const lines = ["character = " + kbToml(character.entry.label)];
    const fields = {
      bind: ["key", "command"],
      unbind: ["key"],
      "macro set": ["scope", "id", "body"],
      "macro add": ["scope", "name", "body"],
      "macro remove": ["scope", "id"],
    };
    for (const change of kb.changes) {
      lines.push("", "[[change]]", "op = " + kbToml(change.op));
      for (const field of fields[change.op]) lines.push(field + " = " + kbToml(change[field]));
    }
    return lines.join("\n") + "\n";
  }

  async function kbReview() {
    const params = character.params;
    if (!params || character.kept || !character.entry || !kb.changes.length) return;
    const seq = character.seq;
    const mine = ++kb.actSeq;
    kbClearPlan();
    const text = kbProposal();
    if (kbBytes(text) > KB_MAX_BYTES) {
      kbActSay("These changes are more than the page passes on at once (" + KB_MAX_BYTES + " bytes): make them in smaller batches.", true);
      return;
    }
    kbActSay("Checking the changes against this character's keys, spells and macros…", false);
    const checked = await runJson(["char", "proposal"], Object.assign({ text: text }, params), true);
    if (seq !== character.seq || mine !== kb.actSeq) return;
    const report = checked.data;
    if (!report || typeof report !== "object" || typeof report.ok !== "boolean") {
      kbActSay(checked.error ? shown(checked.error) : "wowlab char proposal printed something this page does not know.", true);
      return;
    }
    if (!report.ok) {
      const reasons = objects(report.reasons).filter((r) => typeof r.rule === "string" && typeof r.detail === "string");
      kbActSay("The check refused these changes: " + pluralWord(reasons.length, " reason") + ". Nothing is planned.", true);
      const list = byId("kb-reasons");
      for (const r of reasons) {
        const where = Number.isInteger(r.change) && kb.changes[r.change] ? kbChangeWords(kb.changes[r.change]) + ": " : "";
        list.appendChild(make("li", where + visible(r.rule) + ": " + shown(r.detail)));
      }
      list.hidden = reasons.length === 0;
      return;
    }
    // Macros alone are `macros fix`'s; anything with a key, `binds coach`'s.
    const command = kb.changes.some((c) => c.key) ? ["binds", "coach"] : ["macros", "fix"];
    const planParams = withFlavor(command, Object.assign({}, params, { proposal_text: text }));
    kbActSay("Working out what would change…", false);
    const reply = await postRun({ command: command, params: planParams });
    if (seq !== character.seq || mine !== kb.actSeq) return;
    if (reply.error) {
      kbActSay(reply.error, true);
      return;
    }
    const result = reply.result;
    const outcome = result.outcome && typeof result.outcome.text === "string" ? result.outcome : null;
    const offer = result.confirm && result.confirm.stage === "plan" ? result.confirm : null;
    const token = offer && typeof offer.token === "string" && offer.token ? offer.token : null;
    if (!token) {
      let nothing = false;
      try {
        const plan = JSON.parse(result.stdout);
        nothing = result.exit_code === 0 && Boolean(plan) && plan.ok === true && Array.isArray(plan.files) && plan.files.length === 0;
      } catch (_) {
        // no report: the command's own words say why
      }
      kbActSay(nothing ? "Nothing would change: the files already say this." : outcome ? outcome.text : "", !nothing);
      const said = String(result.stderr || "").trim();
      byId("kb-act-said").textContent = shown(said);
      byId("kb-act-said").hidden = !said;
      return;
    }
    kb.pending = { command: command, params: planParams, token: token };
    kbActSay(outcome ? outcome.text : "", false);
    const lines = Array.isArray(offer.plan_lines) ? offer.plan_lines.filter((l) => typeof l === "string") : [];
    byId("kb-plan-lines").textContent = lines.map(shown).join("\n");
    byId("kb-plan-lines").hidden = lines.length === 0;
    byId("kb-plan-box").hidden = false;
    byId("kb-confirm-box").hidden = false;
    byId("kb-confirm-note").textContent = typeof offer.note === "string" ? shown(offer.note) : "";
    const button = byId("kb-confirm");
    if (typeof offer.label === "string" && offer.label) button.textContent = offer.label;
    button.hidden = false;
    button.disabled = false;
    byId("kb-plan-heading").focus();
  }

  // The confirmed run of the plan shown: its command and parameters as the
  // plan ran them, and the server's token; one click, one run. After a
  // write the keys and macros are read again and the changes go.
  async function kbConfirm() {
    const plan = kb.pending;
    if (plan === null) return;
    kb.pending = null;
    const seq = character.seq;
    const mine = ++kb.actSeq;
    const button = byId("kb-confirm");
    button.disabled = true;
    button.hidden = true;
    kbActSay("Writing…", false);
    const reply = await postRun({ command: plan.command, params: plan.params, confirm: plan.token });
    // The store and the install may have changed: the backup line reads again.
    backup.stale = true;
    if (seq !== character.seq || mine !== kb.actSeq) return;
    byId("kb-plan-box").hidden = true;
    if (reply.error) {
      kbActSay(reply.error, true);
      return;
    }
    const result = reply.result;
    const outcome = result.outcome && typeof result.outcome.text === "string" ? result.outcome : null;
    const note = result.confirm && typeof result.confirm.note === "string" ? result.confirm.note : "";
    const said = result.exit_code !== 0 ? String(result.stderr || "").trim() : "";
    kbActSay(outcome ? outcome.text : "", Boolean(outcome && outcome.alert));
    byId("kb-confirm-note").textContent = shown(note);
    byId("kb-confirm-box").hidden = !note;
    byId("kb-act-said").textContent = shown(said);
    byId("kb-act-said").hidden = !said;
    if (result.exit_code !== 0) return;
    kb.changes = [];
    kb.selected = null;
    kbDrawChanges();
    kbDrawEdit();
    const entry = character.entry;
    const params = character.params;
    await loadKeys(entry, params, seq);
    if (seq !== character.seq) return;
    await loadMacros(entry, params, seq);
  }

  byId("kb-review").addEventListener("click", () => kbReview());
  byId("kb-confirm").addEventListener("click", () => kbConfirm());

  // ─── Keybinds: the coach's findings, a copied layout, the cheat sheet (M25-44) ───
  // The findings are `binds coach --json`'s, read when Keybinds reads the
  // keys: each with its words and, where the report gives one, a fix as the
  // changes of a proposal. "Fix" adds those changes to Your changes; the
  // check, the plan and Confirm above do the rest. The keys a finding names
  // are marked on the map. The page judges nothing: which key is costly,
  // which is free and what counts as a conflict are the report's.
  //
  // "Copy their keys" reads another character's `char binds` and makes one
  // change per key that differs, for the commands this character's record
  // lists. "Macros on no action bar" lists the macros `char macros` marks
  // `on_no_bar`, each with Remove. The cheat sheet lays out the keys as the
  // files say, one table a layer, and prints alone.

  // Each part of the report, under the words the panel gives it.
  const KB_FINDINGS = [
    { part: "frequent_on_high_cost", title: "Cast often, on a hard reach" },
    { part: "cast_without_bind", title: "Cast with no key" },
    { part: "bound_never_cast", title: "On a key, not cast in that log" },
    { part: "duplicate_keys", title: "One button on more than one key" },
    { part: "movement_conflicts", title: "On a modifier with a movement key" },
    { part: "modifier_overload", title: "On two or more modifiers" },
  ];

  function kbKeyWords(keys) {
    return objects(keys)
      .filter((k) => typeof k.key === "string")
      .map((k) => visible(k.key) + (typeof k.cost === "number" ? " (cost " + k.cost + ")" : ""))
      .join(", ");
  }

  // One finding as the panel says it: its line, the keys it names and its fix.
  function kbFinding(part, f) {
    const keyList = (keys) => objects(keys).filter((k) => typeof k.key === "string").map((k) => k.key);
    const castWords = (n) => plural(n, "cast", "casts");
    let text = "";
    let keys = [];
    if (part === "frequent_on_high_cost") {
      const share = typeof f.share === "number" ? " (" + Math.round(f.share * 100) + "%)" : "";
      text = visible(String(f.spell_name)) + ": " + castWords(f.casts) + share + ", on " + kbKeyWords(f.keys);
      keys = keyList(f.keys);
    } else if (part === "cast_without_bind") {
      text = visible(String(f.spell_name)) + ": " + castWords(f.casts) + ", " + shown(String(f.detail));
    } else if (part === "bound_never_cast") {
      const name = typeof f.spell_name === "string" ? visible(f.spell_name) : "spell " + numberWords(f.spell_id);
      text = kbKeyWords(f.keys) + ": " + name + ", on " + kbCommandWords(String(f.command));
      keys = keyList(f.keys);
    } else if (part === "duplicate_keys") {
      text = kbCommandWords(String(f.command)) + ": " + shown(String(f.detail));
      keys = keyList(f.keys);
    } else {
      const cost = part === "modifier_overload" && typeof f.cost === "number" ? " (cost " + f.cost + ")" : "";
      text = visible(String(f.key)) + cost + ": " + kbCommandWords(String(f.command)) + ", " + shown(String(f.detail));
      keys = typeof f.key === "string" ? [f.key] : [];
    }
    const fix = f.fix && typeof f.fix === "object" && typeof f.fix.words === "string" ? f.fix : null;
    const noFix = typeof f.no_fix === "string" ? f.no_fix : "";
    return { text: text, keys: keys, fix: fix, noFix: noFix };
  }

  // Key name -> the titles of the findings that name it.
  function kbFlagged() {
    const out = new Map();
    const report = kb.coach;
    if (!report) return out;
    for (const section of KB_FINDINGS) {
      for (const f of objects(report[section.part])) {
        for (const key of kbFinding(section.part, f).keys) {
          if (!out.has(key)) out.set(key, []);
          if (!out.get(key).includes(section.title)) out.get(key).push(section.title);
        }
      }
    }
    return out;
  }

  // What the panel says before the coach is asked. The sentence lives here
  // only (the page's element starts empty): a pick clears the panel to it.
  // A function, not a constant, so a clear before this part of the script
  // has run still finds it.
  function kbCoachIntro() {
    return "The coach reads these keys and your newest combat log with this character's casts.";
  }

  // On "Ask the coach": the picked character's findings. It reads the newest
  // combat log with the character's casts, so it runs on a click, not on
  // every pick.
  async function kbLoadCoach() {
    const params = character.params;
    if (!params) return;
    const seq = character.seq;
    kb.coach = null;
    kb.coachError = null;
    byId("kb-coach-ask").disabled = true;
    kbDrawFindings("Asking the coach about these keys…");
    const reply = await runJson(["binds", "coach"], params);
    if (seq !== character.seq) return;
    byId("kb-coach-ask").disabled = false;
    const report = reply.data;
    const known = report && typeof report === "object" && KB_FINDINGS.every((s) => Array.isArray(report[s.part]));
    if (reply.error || !known) {
      kb.coachError = reply.error ? shown(reply.error) : "wowlab binds coach printed something this page does not know.";
    } else {
      kb.coach = report;
    }
    kbDrawFindings();
    kbDrawMap();
  }

  function kbDrawFindings(saying) {
    const intro = kbCoachIntro();
    const box = byId("kb-findings");
    const said = byId("kb-findings-said");
    box.replaceChildren();
    said.classList.toggle("error", Boolean(kb.coachError));
    const report = kb.coach;
    if (!report) {
      said.textContent = saying || kb.coachError || intro;
      return;
    }
    let found = 0;
    for (const section of KB_FINDINGS) {
      const rows = objects(report[section.part]);
      if (!rows.length) continue;
      found += rows.length;
      box.appendChild(make("h4", section.title + ": " + rows.length));
      const list = make("ul");
      for (const f of rows) {
        const one = kbFinding(section.part, f);
        const item = make("li");
        item.appendChild(make("span", one.text));
        if (one.fix) {
          const words = make("span", "Fix: " + shown(one.fix.words));
          words.className = "kb-fix-words";
          const button = make("button", "Fix");
          button.type = "button";
          button.className = "copy";
          button.disabled = !kb.inUse || !character.params;
          button.setAttribute("aria-label", "Fix: " + shown(one.fix.words));
          button.addEventListener("click", () => kbFix(one.fix));
          item.append(button, words);
        } else if (one.noFix) {
          const words = make("span", "No fix here: " + shown(one.noFix));
          words.className = "kb-fix-words";
          item.appendChild(words);
        }
        list.appendChild(item);
      }
      box.appendChild(list);
    }
    // What could not be judged, each reason once.
    const reasons = [...new Set([
      ...objects(report.cannot_judge).map((c) => c.reason).filter((r) => typeof r === "string"),
      ...(typeof report.layout_cannot_judge === "string" ? [report.layout_cannot_judge] : []),
    ])];
    if (reasons.length) {
      box.appendChild(make("h4", "Not judged: " + reasons.length));
      const list = make("ul");
      for (const reason of reasons) list.appendChild(make("li", shown(reason)));
      box.appendChild(list);
    }
    said.textContent =
      (found ? pluralWord(found, " finding") : "Nothing found") +
      ", from the keys the game saved at the last logout" +
      (report.log && typeof report.log.file === "string" ? " and " + shown(report.log.file) : "") +
      ". A change you confirm here shows in the findings after your next logout.";
  }

  // Said after a fix or a copy when the changes go to the account's file.
  const KB_ACCOUNT_WIDE = "This character uses the account's key bindings: these changes reach every character of the account that uses them.";

  function kbAccountWide(text) {
    return kb.inUse === "account" ? text + " " + KB_ACCOUNT_WIDE : text;
  }

  // A fix's changes added to Your changes, unless a key it binds holds
  // something else now (a change of yours, or a line the record lacks).
  function kbFix(fix) {
    if (!kb.inUse || !character.params) return;
    const changes = objects(fix.changes).filter(
      (c) => typeof c.key === "string" && c.key && ((c.op === "bind" && typeof c.command === "string" && c.command) || c.op === "unbind"),
    );
    if (!changes.length) return;
    for (const c of changes) {
      if (c.op !== "bind") continue;
      const on = kbEffective(c.key);
      if (on !== null && on !== c.command) {
        kbActSay(visible(c.key) + " has " + kbCommandWords(on) + " on it now, so this fix would replace it: pick a key on the map instead.", true);
        return;
      }
    }
    for (const c of changes) kbSetKey(c.key, c.op === "bind" ? c.command : null);
    kbChanged();
    kbActSay(kbAccountWide("Added to your changes: " + shown(fix.words) + "."), false);
  }

  // ─── Keybinds: copy another character's keys ───

  // The other characters the list can read; each option's value is its
  // place in the list, as the picker's.
  function kbFillCopy(read) {
    const picker = byId("kb-copy-from");
    picker.replaceChildren();
    character.entries.forEach((entry, at) => {
      if (entry === character.entry || !readable(entry)) return;
      const option = make("option", visible(entry.label) + (entry.account !== (character.entry || {}).account ? " (" + visible(entry.account) + ")" : ""));
      option.value = String(at);
      picker.appendChild(option);
    });
    if (picker.options.length) picker.value = picker.options[0].value;
    const usable = read && Boolean(kb.inUse) && Boolean(character.params) && picker.options.length > 0;
    picker.disabled = !usable;
    byId("kb-copy").disabled = !usable;
    byId("kb-sheet-show").disabled = !read;
    byId("kb-coach-ask").disabled = !read || !character.params;
  }

  async function kbCopy() {
    const at = byId("kb-copy-from").value;
    if (!/^[0-9]+$/.test(at) || !kb.inUse || !character.params || !character.entry) return;
    const from = character.entries[Number(at)];
    if (!readable(from) || from === character.entry) return;
    const seq = character.seq;
    const mine = ++kb.actSeq;
    const name = visible(from.label);
    const params = { character: from.realm_folder + "/" + from.label, account: from.account };
    const flavor = character.flavor || (typeof from.flavor === "string" && from.flavor ? from.flavor : null);
    if (flavor) params.flavor = flavor;
    kbActSay("Reading the keys of " + name + "…", false);
    const reply = await runJson(["char", "binds"], params);
    if (seq !== character.seq || mine !== kb.actSeq) return;
    const report = reply.data;
    if (reply.error || !report || !Array.isArray(report.keys)) {
      kbActSay(reply.error ? shown(reply.error) : "wowlab char binds printed something this page does not know.", true);
      return;
    }
    const inUse = report.bindings_in_use === "account" || report.bindings_in_use === "character" ? report.bindings_in_use : null;
    if (!inUse) {
      kbActSay("wowlab cannot tell which bindings file " + name + " uses, so its keys are not copied. Log in once on " + name + " with the current lab-addon installed, log out, and try again.", true);
      return;
    }
    if (inUse === "account" && kb.inUse === "account" && from.account === character.entry.account) {
      kbActSay(name + " and this character both use the account's key bindings: they already have the same keys.", false);
      return;
    }
    const rows = new Map();
    for (const row of objects(report.keys)) {
      if (typeof row.key !== "string" || !row.key || typeof row.command !== "string") continue;
      if (!rows.has(row.key)) rows.set(row.key, []);
      rows.get(row.key).push(row);
    }
    if (![...rows.values()].some((list) => list.some((r) => texts(r.sources).includes("record")))) {
      kbActSay(name + " has no lab-addon record of its keys, so wowlab cannot tell every key it has. Log in once on " + name + " with the lab-addon installed, log out, and try again.", true);
      return;
    }
    let made = 0;
    let left = 0;
    let kept = 0;
    for (const key of [...new Set([...rows.keys(), ...kb.rows.keys()])].sort()) {
      const row = kbPrimaryOf(rows.get(key) || [], inUse);
      const want = row && row.command !== "NONE" ? row.command : null;
      if (want !== null && !kb.commands.has(want)) {
        // A change may bind only a command this character's record lists.
        left += 1;
        continue;
      }
      const now = kbEffective(key);
      if (want === null && now !== null && !kb.commands.has(now)) {
        // An addon's, a click or a macro command here: never unbound by a copy.
        kept += 1;
        continue;
      }
      if (now === want) continue;
      kbSetKey(key, want);
      made += 1;
    }
    kbChanged();
    let text = made
      ? "Copied " + pluralWord(made, " key change") + " from " + name + " into Your changes. A key goes to the same action button; what is on each button stays this character's."
      : "Nothing to copy: these keys are already " + name + "'s.";
    if (left) {
      text += " " + pluralWord(left, " key") + " of " + name + (left === 1
        ? " left as it is here: this character's record lists no key for its command."
        : " left as they are here: this character's record lists no key for their commands.");
    }
    if (kept) {
      text += " " + pluralWord(kept, " key") + (kept === 1
        ? " here runs an addon's or a click command and was left as it is."
        : " here run an addon's or a click command and were left as they are.");
    }
    kbActSay(made ? kbAccountWide(text) : text, false);
  }

  byId("kb-copy").addEventListener("click", () => kbCopy());
  byId("kb-coach-ask").addEventListener("click", () => kbLoadCoach());

  // ─── Keybinds: macros on no action bar ───

  function kbDrawUnused() {
    const box = byId("kb-unused");
    box.replaceChildren();
    const report = character.macros && character.macros.report;
    const unused = report
      ? objects(report.macros).filter((m) => (m.on_no_bar === true && m.scope === "character") || (m.shared_on_no_bar === true && m.scope === "account"))
      : [];
    box.hidden = unused.length === 0;
    if (!unused.length) return;
    box.appendChild(make("h4", "Macros on no action bar: " + unused.length));
    box.appendChild(charLine("On no action button the lab-addon recorded. One that another macro, a key or an addon runs is still in use: check before you remove it.", "kb-unused-note"));
    const list = make("ul");
    list.className = "kb-unused-list";
    for (const m of unused) {
      const scope = m.scope === "account" ? "account" : "character";
      const item = make("li");
      item.appendChild(make("span", (scope === "account" ? "Account" : "Character") + " macro “" + visible(String(m.name)) + "”"));
      if (scope === "account") {
        const why = make("span", "An account macro is shared by every character of the account; this only checks this character's bars.");
        why.className = "kb-fix-words";
        item.appendChild(why);
        list.appendChild(item);
        continue;
      }
      const remove = make("button", "Remove");
      remove.type = "button";
      remove.className = "copy";
      const change = kbMacroChange(m.scope, m.id);
      remove.disabled = !character.params || typeof m.id !== "string" || m.scope !== scope || Boolean(change && change.op === "macro remove");
      remove.setAttribute("aria-label", "Remove the " + scope + " macro “" + visible(String(m.name)) + "”");
      remove.addEventListener("click", () => {
        kb.changes = kb.changes.filter((c) => c !== kbMacroChange(m.scope, m.id));
        kb.changes.push({ op: "macro remove", scope: scope, id: m.id, name: typeof m.name === "string" ? m.name : "" });
        kbChanged();
      });
      item.appendChild(remove);
      list.appendChild(item);
    }
    box.appendChild(list);
  }

  // ─── Keybinds: the cheat sheet ───

  function kbDrawSheet() {
    const body = byId("kb-sheet-body");
    body.replaceChildren();
    const label = character.entry ? visible(character.entry.label) : "";
    byId("kb-sheet-title").textContent = "Keys of " + label;
    // The drawn keys in the drawing's order, then the others by name.
    const order = [];
    for (const group of KB_GROUPS) for (const row of group.rows) for (const k of row) if (k) order.push(k);
    const caps = new Map(order.map((k) => [k[0], k[1] || k[0]]));
    const layers = [
      { title: "No modifier", mod: "" },
      { title: "Shift", mod: "SHIFT" },
      { title: "Ctrl", mod: "CTRL" },
      { title: "Alt", mod: "ALT" },
      { title: "Cmd (Meta)", mod: "META" },
      { title: "More than one modifier", mod: null },
    ];
    // A key's table: its one modifier, a left or right one folded into it;
    // null for two or more.
    const tableOf = (mods) => {
      if (mods === "" || mods.includes("-")) return mods === "" ? "" : null;
      const side = /^[LR](SHIFT|CTRL|ALT|META)$/.exec(mods);
      return side ? side[1] : mods;
    };
    const keys = [...kb.rows.keys()];
    const rank = (base) => {
      const at = order.findIndex((k) => k[0] === base);
      return at < 0 ? order.length : at;
    };
    let shownKeys = 0;
    for (const layer of layers) {
      const here = keys
        .filter((key) => {
          const split = kbSplit(key);
          return tableOf(split.mods) === layer.mod;
        })
        .map((key) => ({ key: key, row: kbPrimary(key) }))
        .filter((k) => k.row && k.row.command !== "NONE")
        .sort((a, b) => {
          const ra = rank(kbSplit(a.key).base);
          const rb = rank(kbSplit(b.key).base);
          return ra !== rb ? ra - rb : a.key < b.key ? -1 : a.key > b.key ? 1 : 0;
        });
      if (!here.length) continue;
      shownKeys += here.length;
      const table = make("table");
      table.className = "kb-sheet-table";
      table.appendChild(make("caption", layer.title));
      const rows = make("tbody");
      for (const k of here) {
        const line = make("tr");
        const split = kbSplit(k.key);
        const base = split.base;
        // A left or right modifier keeps its full name; the others their cap.
        const cap = layer.mod === null || split.mods !== layer.mod ? k.key : caps.get(base) || base;
        const head = make("th", visible(cap));
        head.scope = "row";
        line.append(head, make("td", kbWhat(k.row)));
        rows.appendChild(line);
      }
      table.appendChild(rows);
      body.appendChild(table);
    }
    if (!shownKeys) body.appendChild(charLine("No key is bound.", "char-none"));
    byId("kb-sheet-note").textContent =
      "The keys as the game's files have them, saved at the last logout" + (kb.changes.length ? "; your changes are not on it until you confirm them." : ".");
  }

  byId("kb-sheet-show").addEventListener("click", () => {
    const sheet = byId("kb-sheet");
    const open = sheet.hidden;
    if (open) kbDrawSheet();
    sheet.hidden = !open;
    byId("kb-sheet-show").setAttribute("aria-expanded", open ? "true" : "false");
    if (open) byId("kb-sheet-title").focus();
  });
  byId("kb-sheet-close").addEventListener("click", () => {
    byId("kb-sheet").hidden = true;
    byId("kb-sheet-show").setAttribute("aria-expanded", "false");
    byId("kb-sheet-show").focus();
  });
  // The browser's own print dialog; the page's print rules show the sheet alone.
  byId("kb-sheet-print").addEventListener("click", () => {
    if (typeof window.print === "function") window.print();
  });

  // What a new pick or a cleared view leaves of these parts.
  function kbClearExtras() {
    kb.coach = null;
    kb.coachError = null;
    byId("kb-findings").replaceChildren();
    byId("kb-findings-said").textContent = kbCoachIntro();
    byId("kb-findings-said").classList.remove("error");
    byId("kb-coach-ask").disabled = true;
    byId("kb-unused").replaceChildren();
    byId("kb-unused").hidden = true;
    byId("kb-copy-from").replaceChildren();
    byId("kb-copy-from").disabled = true;
    byId("kb-copy").disabled = true;
    byId("kb-sheet").hidden = true;
    byId("kb-sheet-body").replaceChildren();
    byId("kb-sheet-show").disabled = true;
    byId("kb-sheet-show").setAttribute("aria-expanded", "false");
  }

  // ─── the history panel (M17-03, §19 CW-2) ───
  // Laid out from `char history --json` for the character picked: one row
  // per save of its WowLab.lua, oldest first, from every snapshot in
  // wowlab's store and the file in the game folder. A save's time is the
  // file's modification time, so a restored file shows as a later save; the
  // report marks it (`same_bytes_as_ns`) and the panel says so. Every item,
  // slot, spec and currency name, and every reason, is the report's; this
  // script compares only the level, the equipped item level and the spec id
  // of two saves next to each other. The charts are inline SVG built here
  // from those numbers alone (no text of the report goes into them but a
  // date and a number), hidden from screen readers; the table under them
  // holds the same values and is what a screen reader reads.

  // The SVG namespace: a name the DOM needs to make SVG elements, not an
  // address. Nothing is fetched from it.
  const SVG_NS = "http://www.w3.org/2000/svg";
  // The chart's drawing box, in its own units: the SVG scales to the panel.
  const CHART = { width: 360, height: 110, left: 10, right: 10, top: 10, bottom: 12 };

  // Shapes for a chart drawn from numbers only (M25-14, the Practice
  // timeline): every coordinate goes through `svgNum`, so nothing but a
  // number reaches an attribute; the class is the caller's literal.
  function svgNum(n) {
    const v = Number(n);
    return Number.isFinite(v) ? String(Math.round(v * 10) / 10) : "0";
  }

  function svgChart(width, height) {
    const chart = document.createElementNS(SVG_NS, "svg");
    chart.setAttribute("viewBox", "0 0 " + svgNum(width) + " " + svgNum(height));
    chart.setAttribute("aria-hidden", "true");
    chart.classList.add("history-svg");
    return chart;
  }

  function svgLine(chart, points, kind) {
    const line = document.createElementNS(SVG_NS, "polyline");
    line.setAttribute("points", points.map(([x, y]) => svgNum(x) + "," + svgNum(y)).join(" "));
    line.classList.add(kind);
    chart.appendChild(line);
    return line;
  }

  function svgDot(chart, x, y, r, kind) {
    const dot = document.createElementNS(SVG_NS, "circle");
    dot.setAttribute("cx", svgNum(x));
    dot.setAttribute("cy", svgNum(y));
    dot.setAttribute("r", svgNum(r));
    dot.classList.add(kind);
    chart.appendChild(dot);
    return dot;
  }

  function svgLabel(chart, x, y, text, kind) {
    const label = document.createElementNS(SVG_NS, "text");
    label.setAttribute("x", svgNum(x));
    label.setAttribute("y", svgNum(y));
    label.textContent = String(text);
    label.classList.add(kind);
    chart.appendChild(label);
    return label;
  }

  const HISTORY_FEW =
    "History appears once there are two different saves of this character (the file in the game " +
    "folder counts as one). The game saves it when you log out or type /reload; take a backup after " +
    "you log out or /reload (Take a backup now under Backups, or wowlab snap create); a backup " +
    "taken while you are still playing keeps the save from before.";

  async function loadHistory(entry, params, seq) {
    // A character with no save that could be read ends with an error and
    // still prints its report: the report says why, so it is drawn.
    const reply = await runJson(["char", "history"], params, true);
    if (seq !== character.seq) return;
    const report = reply.data;
    if (!report || !Array.isArray(report.rows)) {
      charError(byId("char-history"), reply, "char history");
      const why = "The saves could not be read. About this data says why.";
      byId("char-timeline").replaceChildren(charLine(why, "char-none"));
      return;
    }
    drawHistory(report);
  }

  const historyNum = (v) => (typeof v === "number" && Number.isFinite(v) ? v : null);

  // The date part of `localTime`, for a chart's axis.
  function dayOf(ns) {
    return localTime(ns).split(" ")[0];
  }

  function historySpec(row) {
    const spec = row.spec && typeof row.spec === "object" ? row.spec : {};
    if (typeof spec.id !== "number") return notRecorded(spec.absent);
    if (typeof row.spec_name === "string" && row.spec_name) return visible(row.spec_name);
    return "spec id " + spec.id;
  }

  function historyLevel(row) {
    return historyNum(row.level) === null ? notRecorded(row.level_absent) : String(row.level);
  }

  // An equipped item level to one decimal; the exact figure goes in a title.
  function oneDecimal(v) {
    return v.toFixed(1);
  }

  // Two different item levels that read the same to one decimal are shown
  // exactly, so a change never reads as "8.2 to 8.2".
  function twoDecimals(a, b) {
    return a !== b && oneDecimal(a) === oneDecimal(b) ? [String(a), String(b)] : [oneDecimal(a), oneDecimal(b)];
  }

  function historyItemLevel(row) {
    const v = historyNum(row.item_level);
    return v === null ? notRecorded(row.item_level_absent) : oneDecimal(v);
  }

  // Where a save was found: how many snapshots hold it, and the game folder.
  function historyHeld(row) {
    const held = [];
    const snaps = texts(row.snapshots).length;
    if (snaps) held.push(count(snaps, "snapshot", "snapshots"));
    if (row.live === true) held.push("the game folder");
    return held.length ? held.join(" and ") : "nowhere listed";
  }

  function historyRestored(row) {
    return historyNum(row.same_bytes_as_ns) === null
      ? ""
      : "Same contents as the save of " + localTime(row.same_bytes_as_ns) +
          ": likely restored, so this time is when it was put back.";
  }

  // ─── the Timeline (M25-13): Progress and What changed as one card ───
  // One timeline from `char history --json`: the level and the equipped item
  // level as two lines, one step per save (not spaced by time), and under
  // them a strip with a marker for each save that changed something (an item
  // put on, with its icon; a profession's skill up; a level up; a talent or
  // spec change; a restore). Hovering or focusing a marker says the save's
  // summary; clicking it opens that save's changes in place, in the words
  // `char history`'s text output prints for it (the report's `texts`). A
  // range (week, month, all) keeps the saves up to a week or 30 days before
  // the newest. Each save is compared with the save before it in the whole
  // history, so a range starts with that save's real change. The chart is
  // SVG built from numbers alone and hidden from screen readers; the
  // figures, the markers' names and the table under About this data say
  // the same in words.

  // The ranges: key, the button's word, and nanoseconds back from the newest save.
  const TIMELINE_RANGES = [
    ["week", "Week", 7 * 86400 * 1e9],
    ["month", "Month", 30 * 86400 * 1e9],
    ["all", "All", null],
  ];
  // What is drawn now: the whole history, its report, the range picked and
  // the save open (by its save time).
  const timeline = { rows: [], report: null, range: "all", open: null };

  // The chart of the saves in range: each series a line, broken where a save
  // does not record it, with a dot on each value. Every series is scaled to
  // its own lowest and highest value, so both lines use the chart's height.
  // A save's step is the centre of its column, as its marker's is in the strip.
  function timelineChart(series, steps) {
    const c = CHART;
    const down = c.height - c.top - c.bottom;
    const xOf = (i) => (c.width * (i + 0.5)) / steps;
    const fixed = (n) => String(Math.round(n * 10) / 10);
    const chart = document.createElementNS(SVG_NS, "svg");
    chart.setAttribute("viewBox", "0 0 " + c.width + " " + c.height);
    chart.setAttribute("aria-hidden", "true");
    chart.classList.add("history-svg");
    const axis = document.createElementNS(SVG_NS, "polyline");
    axis.setAttribute("points", "0," + fixed(c.top + down) + " " + c.width + "," + fixed(c.top + down));
    axis.classList.add("history-axis");
    chart.appendChild(axis);
    let drew = false;
    for (const [values, lineClass, dotClass] of series) {
      const known = values.filter((v) => v !== null);
      if (!known.length) continue;
      const low = Math.min(...known);
      const high = Math.max(...known);
      const yOf = (v) => (high === low ? c.top + down / 2 : c.top + (down * (high - v)) / (high - low));
      let run = [];
      const runs = [];
      values.forEach((v, i) => {
        if (v === null) {
          if (run.length) runs.push(run);
          run = [];
        } else {
          run.push(fixed(xOf(i)) + "," + fixed(yOf(v)));
        }
      });
      if (run.length) runs.push(run);
      for (const points of runs) {
        if (points.length < 2) continue;
        const line = document.createElementNS(SVG_NS, "polyline");
        line.setAttribute("points", points.join(" "));
        line.classList.add(lineClass);
        chart.appendChild(line);
      }
      values.forEach((v, i) => {
        if (v === null) return;
        const dot = document.createElementNS(SVG_NS, "circle");
        dot.setAttribute("cx", fixed(xOf(i)));
        dot.setAttribute("cy", fixed(yOf(v)));
        dot.setAttribute("r", "4");
        dot.classList.add(dotClass);
        chart.appendChild(dot);
        drew = true;
      });
    }
    return drew ? chart : null;
  }

  // The figures of two saves: "4.7 → 8.2", with the gain beside it.
  function progressFigure(word, was, now, shownAs) {
    const box = make("div");
    box.className = "progress-figure";
    const label = make("span", word);
    label.className = "progress-word";
    box.appendChild(label);
    let text;
    if (now === null) text = "—";
    else if (was === null || was === now) text = shownAs(now);
    else {
      const pair = shownAs === oneDecimal ? twoDecimals(was, now) : [shownAs(was), shownAs(now)];
      text = pair[0] + " → " + pair[1];
    }
    const value = make("span", text);
    value.className = "progress-value";
    box.appendChild(value);
    if (was !== null && now !== null && now !== was) {
      const diff = now - was;
      // A change too small to show rounded is written exactly, never "+0.0".
      const size = Math.abs(diff);
      const rounded = shownAs(size);
      const words = Number(rounded) === 0 ? String(Math.round(size * 10000) / 10000) : rounded;
      const gain = make("span", (diff > 0 ? "+" : "−") + words);
      gain.className = diff > 0 ? "progress-gain" : "progress-loss";
      box.appendChild(gain);
    }
    return box;
  }

  // The first and the last value the saves record, oldest first.
  function firstLast(values) {
    const known = values.filter((v) => v !== null);
    if (!known.length) return [null, null];
    return [known[0], known[known.length - 1]];
  }

  // An item's name in its quality colour, from its link's colour code.
  function itemName(item) {
    const name = make("span", visible(String(item.name)));
    name.className = "item-name";
    const colour = colourClass(linkColour(item.link));
    if (colour) name.classList.add(colour);
    return name;
  }

  // A change that put a better item, or any item, in a slot.
  function isUpgrade(g) {
    const before = g.before && typeof g.before === "object" ? g.before : null;
    const after = g.after && typeof g.after === "object" ? g.after : null;
    if (!after) return false;
    if (!before) return true;
    const was = historyNum(before.item_level);
    const now = historyNum(after.item_level);
    return was !== null && now !== null && now > was;
  }

  // At most this many item names in one summary; "and N more" after them.
  const CHANGE_ITEMS = 3;

  // What a save changed since the save before it (null for the oldest):
  // `marks`, each [kind, words], the first the one its marker shows; and
  // `items`, the gear changes its summary names.
  function timelineMarks(row, prev) {
    const restored = historyNum(row.same_bytes_as_ns) !== null;
    if (!prev) return { marks: restored ? [["restored", restoredWords(row)]] : [], items: [] };
    const marks = [];
    const gear = objects(row.gear_changes);
    const upgrades = gear.filter(isUpgrade);
    const items = (upgrades.length ? upgrades : gear).filter((g) => g.after && typeof g.after === "object");
    if (gear.length) {
      const others = gear.length - upgrades.length;
      let words;
      if (!upgrades.length) words = count(gear.length, "gear change", "gear changes");
      else if (!others) words = count(upgrades.length, "upgrade", "upgrades");
      else words = count(upgrades.length, "upgrade", "upgrades") + ", " + count(others, "other gear change", "other gear changes");
      marks.unshift([items.length ? "item" : "gear", words]);
    }
    const was = historyNum(prev.level);
    const now = historyNum(row.level);
    if (was !== null && now !== null && now > was) marks.unshift(["level", "Reached level " + now]);
    else if (was !== null && now !== null && now < was) marks.push(["level", "Down to level " + now]);
    for (const p of objects(row.profession_changes)) {
      const words = professionRise(p);
      if (words) marks.push(["profession", words]);
    }
    const specFrom = historyNum(row.spec_changed_from);
    if (specFrom !== null) {
      const to = row.spec && typeof row.spec === "object" ? row.spec.id : null;
      marks.push(["talent", "Spec " + specWords(specFrom, row.spec_changed_from_name) + " to " + specWords(to, row.spec_name)]);
    } else if (row.talents_changed === true) {
      marks.push(["talent", "Talents changed"]);
    }
    // A restore comes first, and what changed with it came back with the
    // save it repeats: no upgrade, level up or item is claimed for it.
    if (restored) {
      const kinds = new Set(marks.map((m) => m[0]));
      const back = [];
      if (kinds.has("level") && now !== null) back.push("level " + now);
      if (kinds.has("item") || kinds.has("gear")) back.push("gear");
      if (kinds.has("profession")) back.push("professions");
      if (kinds.has("talent")) back.push(specFrom !== null ? "spec and talents" : "talents");
      const out = [["restored", restoredWords(row)]];
      if (back.length) out.push(["restored", back.join(", ") + " as in that save"]);
      return { marks: out, items: [] };
    }
    // The marker shows an item's icon first, else a level up, else the rest.
    const order = ["item", "level", "profession", "talent", "gear"];
    marks.sort((a, b) => order.indexOf(a[0]) - order.indexOf(b[0]));
    return { marks: marks, items: items };
  }

  // "Put back from a backup: the save of Nov 3".
  function restoredWords(row) {
    const day = playedDay(row.same_bytes_as_ns);
    return "Put back from a backup" + (day ? ": the save of " + day : "");
  }

  // A spec as a marker names it: its name, else its id.
  function specWords(id, name) {
    if (hubStr(name)) return visible(name);
    return typeof id === "number" ? "spec id " + id : "not recorded";
  }

  // A profession's rise in words (learned, its skill up, its cap up), or
  // null when it did not rise.
  function professionRise(p) {
    const name = hubStr(p.name) ? visible(p.name) : "Skill line " + visible(String(p.skill_line));
    const after = historyNum(p.after);
    const before = historyNum(p.before);
    const capAfter = historyNum(p.max_after);
    const capBefore = historyNum(p.max_before);
    if (p.listed_after === false) return null;
    if (p.listed_before === false) return name + " learned" + (after !== null ? ", at " + after : "");
    const parts = [];
    if (after !== null && before !== null && after > before) parts.push(before + " → " + after);
    if (capAfter !== null && capBefore !== null && capAfter > capBefore) parts.push("cap " + capBefore + " → " + capAfter);
    return parts.length ? name + " " + parts.join(", ") : null;
  }

  const NO_MARK = "no change in level, gear, professions or talents";

  // A save's summary in one line of text: its day, its marks, the items.
  function timelineSummary(row, found) {
    const day = playedDay(row.saved_at_ns) || "Time unknown";
    const parts = found.marks.map((m) => m[1]);
    let text = day + ": " + (parts.length ? parts.join(" · ") : NO_MARK);
    const names = found.items.slice(0, CHANGE_ITEMS).map((g) => visible(String(g.after.name)));
    if (names.length) {
      text += ": " + names.join(", ");
      if (found.items.length > CHANGE_ITEMS) text += " and " + (found.items.length - CHANGE_ITEMS) + " more";
    }
    return text;
  }

  // The same summary as the hover line shows it: the item names in colour.
  function summaryLine(row, found) {
    const line = make("span");
    line.className = "change-what";
    const day = make("span", (playedDay(row.saved_at_ns) || "Time unknown") + ": ");
    day.className = "change-when";
    line.appendChild(day);
    const parts = found.marks.map((m) => m[1]);
    line.appendChild(make("span", parts.length ? parts.join(" · ") : NO_MARK));
    if (found.items.length) {
      line.appendChild(make("span", ": "));
      found.items.slice(0, CHANGE_ITEMS).forEach((g, at) => {
        if (at) line.appendChild(make("span", ", "));
        line.appendChild(itemName(g.after));
      });
      if (found.items.length > CHANGE_ITEMS) line.appendChild(make("span", " and " + (found.items.length - CHANGE_ITEMS) + " more"));
    }
    return line;
  }

  // The glyph a marker shows when it has no icon, by its first mark.
  const MARK_GLYPHS = { level: "▲", item: "◆", gear: "◆", profession: "⚒", talent: "✦", restored: "↺" };

  // An item's icon address from the report's `item_icons`, or null.
  function historyIcon(report, item) {
    if (!report || !item || typeof item.item_id !== "number") return null;
    const found = objects(report.item_icons).find((i) => i.item_id === item.item_id);
    return found && typeof found.url === "string" ? found.url : null;
  }

  // One save's changes, opened in place: the head line and the lines under
  // it as `char history`'s text prints them (the report's `texts`), else,
  // from a report without them, the panel's own words.
  function timelineDiff(row, prev) {
    const box = make("div");
    box.className = "timeline-diff";
    const text = objects(timeline.report && timeline.report.texts).find((t) => t.saved_at_ns === row.saved_at_ns);
    const lines = text ? texts(text.lines) : historyChanges(row, prev);
    const head = make("h4", text && typeof text.head === "string" ? shown(text.head) : localTime(row.saved_at_ns));
    head.className = "timeline-diff-head";
    const list = make("ul");
    list.className = "timeline-diff-lines";
    for (const line of lines) list.appendChild(make("li", shown(line)));
    const close = make("button", "Close");
    close.type = "button";
    close.className = "link-button timeline-close";
    close.addEventListener("click", () => {
      timeline.open = null;
      drawTimeline();
    });
    box.append(head, list, close);
    return box;
  }

  // The range buttons, the one picked pressed. Plain buttons in a row: the
  // page promises no composite-widget keyboard, so the row has no role.
  function timelineRanges() {
    const bar = make("div");
    bar.className = "timeline-ranges";
    for (const [key, word] of TIMELINE_RANGES) {
      const button = make("button", word);
      button.type = "button";
      button.className = "timeline-range";
      button.setAttribute("aria-pressed", key === timeline.range ? "true" : "false");
      button.addEventListener("click", () => {
        timeline.range = key;
        timeline.open = null;
        drawTimeline();
      });
      bar.appendChild(button);
    }
    return bar;
  }

  // The saves in the range picked, each with its index in the whole history.
  function inRange(rows) {
    const all = rows.map((r, i) => [r, i]);
    const span = TIMELINE_RANGES.find((r) => r[0] === timeline.range);
    if (!span || span[2] === null || !rows.length) return all;
    const newest = rows[rows.length - 1].saved_at_ns;
    return all.filter(([r]) => r.saved_at_ns >= newest - span[2]);
  }

  function drawTimeline() {
    const box = byId("char-timeline");
    box.replaceChildren();
    const rows = timeline.rows;
    if (!rows.length) {
      box.appendChild(charLine("No save of this character could be read. About this data says why.", "char-none"));
      return;
    }
    const several = rows.length > 1;
    if (several) box.appendChild(timelineRanges());
    const kept = inRange(rows);
    const picked = kept.map(([r]) => r);
    const levels = picked.map((r) => historyNum(r.level));
    const ilvls = picked.map((r) => historyNum(r.item_level));
    const [levelWas, levelNow] = firstLast(levels);
    const [ilvlWas, ilvlNow] = firstLast(ilvls);
    const many = picked.length > 1;
    const figures = make("div");
    figures.className = "progress-figures";
    figures.append(
      progressFigure("Level", many ? levelWas : null, levelNow, String),
      progressFigure("Equipped item level", many ? ilvlWas : null, ilvlNow, oneDecimal),
    );
    box.appendChild(figures);
    if (!several) {
      box.appendChild(
        charLine(
          character.kept
            ? "One save in your backups."
            : "One save so far. Take a backup after you next log out, and the change shows here.",
          "progress-caption",
        ),
      );
      return;
    }
    const drawing = make("div");
    drawing.className = "timeline-drawing";
    if (many) {
      const chart = timelineChart(
        [[levels, "history-line", "history-dot"], [ilvls, "timeline-ilvl", "timeline-ilvl-dot"]],
        picked.length,
      );
      if (chart) drawing.appendChild(chart);
    }
    // The hover line is for the eye only and is no live region: a marker's
    // own name (its aria-label) is the same summary, read when it is focused.
    const hover = make("p");
    hover.className = "timeline-hover";
    const strip = make("ol");
    strip.className = "timeline-marks";
    strip.setAttribute("aria-label", "Each save, oldest first");
    let marked = 0;
    for (const [row, at] of kept) {
      const slot = make("li");
      slot.className = "timeline-slot";
      const found = timelineMarks(row, at ? rows[at - 1] : null);
      if (found.marks.length) {
        marked += 1;
        const kind = found.marks[0][0];
        const summary = timelineSummary(row, found);
        const button = make("button");
        button.type = "button";
        button.className = "timeline-mark mark-" + kind;
        button.title = summary;
        button.setAttribute("aria-label", summary);
        button.setAttribute("aria-expanded", timeline.open === row.saved_at_ns ? "true" : "false");
        const url = kind === "item" ? historyIcon(timeline.report, found.items[0].after) : null;
        if (url) button.appendChild(picture(url, "icon"));
        else {
          const glyph = make("span", MARK_GLYPHS[kind] || "•");
          glyph.className = "mark-glyph";
          button.appendChild(glyph);
        }
        const tell = () => hover.replaceChildren(summaryLine(row, found));
        button.addEventListener("mouseenter", tell);
        button.addEventListener("focus", tell);
        button.addEventListener("click", () => {
          timeline.open = timeline.open === row.saved_at_ns ? null : row.saved_at_ns;
          drawTimeline();
        });
        slot.appendChild(button);
      }
      strip.appendChild(slot);
    }
    drawing.appendChild(strip);
    box.appendChild(drawing);
    if (many) {
      const legend = make("p");
      legend.className = "timeline-legend";
      for (const [word, cls] of [["Level", "key-level"], ["Equipped item level", "key-ilvl"]]) {
        const span = make("span", word);
        span.className = "timeline-key " + cls;
        legend.appendChild(span);
      }
      box.appendChild(legend);
    }
    if (!marked) box.appendChild(charLine("No save in this range changed level, gear, professions or talents.", "progress-caption"));
    box.appendChild(hover);
    const open = kept.find(([row]) => row.saved_at_ns === timeline.open);
    if (open) box.appendChild(timelineDiff(open[0], open[1] ? rows[open[1] - 1] : null));
    const first = picked[0];
    const last = picked[picked.length - 1];
    const span = many
      ? count(picked.length, "save", "saves") + ", " + playedDay(first.saved_at_ns) + " to " +
        playedDay(last.saved_at_ns) + ", one step per save"
      : "One save in this range, " + playedDay(first.saved_at_ns) + "; " + count(rows.length, "save", "saves") + " in all";
    box.appendChild(charLine(span, "progress-caption"));
  }

  // The charts' values, one row per save, oldest first: what a screen
  // reader reads in their place.
  function historyTable(rows) {
    const wrap = make("div");
    wrap.className = "history-table";
    wrap.setAttribute("role", "region");
    wrap.setAttribute("aria-label", "Each save as a table");
    wrap.tabIndex = 0;
    const table = make("table");
    table.className = "char-table";
    table.appendChild(make("caption", "Each save, oldest first: the values the Timeline draws"));
    const head = make("tr");
    for (const word of ["Saved", "Level", "Equipped item level", "Spec", "Held in"]) {
      const th = make("th", word);
      th.scope = "col";
      head.appendChild(th);
    }
    const thead = make("thead");
    thead.appendChild(head);
    const body = make("tbody");
    for (const row of rows) {
      const tr = make("tr");
      const saved = make("th", localTime(row.saved_at_ns));
      saved.scope = "row";
      const restored = historyRestored(row);
      if (restored) {
        saved.appendChild(make("small", ", likely restored (same as " + localTime(row.same_bytes_as_ns) + ")"));
        saved.title = restored;
      }
      tr.appendChild(saved);
      for (const text of [historyLevel(row), historyItemLevel(row), historySpec(row), historyHeld(row)]) {
        tr.appendChild(make("td", text));
      }
      const exact = historyNum(row.item_level);
      if (exact !== null) tr.children[2].title = "exact: " + String(exact);
      body.appendChild(tr);
    }
    table.append(thead, body);
    wrap.appendChild(table);
    return wrap;
  }

  function historyItem(item) {
    if (!item || typeof item !== "object") return "empty";
    return visible(String(item.name)) + " (item level " + numberWords(item.item_level) + ")";
  }

  // One gear change, in `char history`'s words: another item; the same item
  // id as a different instance (the link's parts the report lists in
  // `differs`); or the same instance at another item level.
  function historyGear(g) {
    const slot =
      typeof g.slot_name === "string" && g.slot_name ? visible(g.slot_name) : "slot " + visible(String(g.slot));
    const before = g.before && typeof g.before === "object" ? g.before : null;
    const after = g.after && typeof g.after === "object" ? g.after : null;
    const differs = texts(g.differs);
    let what;
    if (before && after && !(differs.length === 1 && differs[0] === "item id")) {
      const parts = differs.filter((d) => d !== "item level").map(visible);
      const level = differs.includes("item level")
        ? "item level " + numberWords(before.item_level) + " to " + numberWords(after.item_level) +
          " (the client's figure)"
        : "";
      if (parts.length) {
        what =
          historyItem(after) + ", same item id, a different instance (" + parts.join(", ") + "); before: " +
          historyItem(before);
        if (level) what += "; " + level;
      } else if (level) {
        what = visible(String(after.name)) + ", same instance, " + level;
      } else {
        what = historyItem(before) + " to " + historyItem(after);
      }
    } else {
      what = historyItem(before) + " to " + historyItem(after);
    }
    return slot + ": " + what;
  }

  function historyCurrency(c) {
    const amount = (n) => (historyNum(n) === null ? "not listed" : String(n));
    const name = typeof c.name === "string" && c.name ? visible(c.name) : "currency " + visible(String(c.id));
    return name + ": " + amount(c.before) + " to " + amount(c.after);
  }

  // What changed at `row` since `prev`, the save before it, in words.
  function historyChanges(row, prev) {
    const out = [];
    const restored = historyRestored(row);
    if (restored) out.push(restored);
    if (!prev) {
      out.push("The oldest save wowlab has.");
      return out;
    }
    // A value both saves record is compared; one that only one save records
    // is said to be so, never counted as a change. `compared` names what was
    // compared, for the sentence when nothing changed.
    let changed = 0;
    const compared = [];
    const compare = (label, was, now, words) => {
      if (was === null && now === null) return;
      if (was === null || now === null) out.push(label + ": not recorded in one of the two saves.");
      else {
        compared.push(label.toLowerCase());
        if (was === now) return;
        changed += 1;
        out.push(words(was, now));
      }
    };
    compare("Level", historyNum(prev.level), historyNum(row.level), (a, b) => "Level " + a + " to " + b);
    compare(
      "Equipped item level",
      historyNum(prev.item_level),
      historyNum(row.item_level),
      (a, b) => {
        const [x, y] = twoDecimals(a, b);
        return "Equipped item level " + x + " to " + y + " (the client's figure)";
      },
    );
    const specOf = (r) => (r.spec && typeof r.spec.id === "number" ? r.spec.id : null);
    compare("Spec", specOf(prev), specOf(row), () => "Spec " + historySpec(prev) + " to " + historySpec(row));
    if (typeof row.gear_not_compared === "string") out.push("Gear not compared: " + visible(row.gear_not_compared));
    else compared.push("gear");
    for (const g of objects(row.gear_changes)) {
      changed += 1;
      out.push(historyGear(g));
    }
    if (typeof row.currencies_not_compared === "string") {
      out.push("Currencies not compared: " + visible(row.currencies_not_compared));
    } else {
      compared.push("currencies");
    }
    for (const c of objects(row.currency_changes)) {
      changed += 1;
      out.push(historyCurrency(c));
    }
    if (typeof row.currency_panel_changed === "string") out.push(visible(row.currency_panel_changed));
    if (!changed && compared.length) {
      out.push("No change in what both saves record (" + compared.join(", ") + ").");
    }
    return out;
  }

  // The saves, newest first, each with what changed since the one before.
  function historyList(rows) {
    const list = make("ol");
    list.className = "history-list";
    for (let i = rows.length - 1; i >= 0; i--) {
      const item = make("li");
      item.appendChild(make("strong", localTime(rows[i].saved_at_ns)));
      const changes = make("ul");
      for (const text of historyChanges(rows[i], i ? rows[i - 1] : null)) changes.appendChild(make("li", text));
      item.appendChild(changes);
      list.appendChild(item);
    }
    return list;
  }

  // The copies that could not be read, and the snapshots that did not load.
  function historyMissing(box, report) {
    const bad = objects(report.unreadable);
    if (bad.length) {
      box.appendChild(make("h4", "Could not read " + count(bad.length, "copy", "copies")));
      const list = make("ul");
      list.className = "char-slots";
      for (const copy of bad) {
        const where =
          copy.where === "install" ? "the file in the game folder" : "snapshot " + visible(String(copy.snapshot_id));
        list.appendChild(make("li", where + ": " + shown(String(copy.reason))));
      }
      box.appendChild(list);
    }
    const damaged = objects(report.damaged_snapshots);
    if (damaged.length) {
      box.appendChild(
        make(
          "h4",
          count(damaged.length, "snapshot", "snapshots") +
            " did not load, so wowlab cannot tell whether they hold this character",
        ),
      );
      const list = make("ul");
      list.className = "char-slots";
      for (const d of damaged) list.appendChild(make("li", visible(String(d.name)) + ": " + shown(String(d.reason))));
      box.appendChild(list);
    }
  }

  function drawHistory(report) {
    const box = byId("char-history");
    box.replaceChildren();
    const rows = objects(report.rows).filter((r) => historyNum(r.saved_at_ns) !== null);
    timeline.rows = rows;
    timeline.report = report;
    timeline.open = null;
    drawTimeline();
    if (rows.length < 2) {
      const so = rows.length
        ? "One save of this character so far, written " + localTime(rows[0].saved_at_ns) + "."
        : "No save of this character could be read.";
      box.appendChild(charLine(so, "char-count"));
      if (!character.kept) box.appendChild(charLine(HISTORY_FEW, "char-line"));
    } else {
      const span =
        count(rows.length, "save", "saves") + ", " + dayOf(rows[0].saved_at_ns) + " to " +
        dayOf(rows[rows.length - 1].saved_at_ns) + ". A time is the file's modification time: when the game " +
        "wrote it at logout or /reload, or when a restore put it back.";
      box.appendChild(charLine(span, "char-count"));
    }
    if (rows.length) box.appendChild(historyTable(rows));
    if (rows.length >= 2) {
      box.appendChild(make("h4", "Changes, newest first"));
      box.appendChild(historyList(rows));
    }
    historyMissing(box, report);
    const notes = texts(report.notes);
    if (notes.length) {
      box.appendChild(make("h4", "On what these figures are"));
      box.appendChild(charNotes(notes));
    }
  }

  // ─── the looks tab (M14-04, §16.3) ───
  // "Download tables and write the page" runs `looks page` (no parameters: its default place
  // under the data folder's pages/, never `--out`), then reads that file
  // from /api/looks-page, whose path the server builds itself, and puts the
  // text in #looks-frame as its document. The frame is sandboxed with
  // allow-scripts alone, so the page runs its own script (allowed by hash in
  // the server's CSP) in an origin of its own, and reaches nothing here.
  // The page's text goes nowhere else: never into this document.

  const looks = { seq: 0 };

  function looksSay(text, isError) {
    const node = byId("looks-status");
    announce(node, text, Boolean(isError));
    node.classList.toggle("error", Boolean(isError));
  }

  function count(n, one, many) {
    return String(n) + " " + (n === 1 ? one : many);
  }

  // Where the page is, as the CLI prints it, with a Copy button.
  function drawWhere(path) {
    const box = byId("looks-where");
    box.replaceChildren();
    if (typeof path !== "string" || !path) {
      box.hidden = true;
      return;
    }
    const text = make("code", shown(path));
    box.append("Written to ", text, copyButton(path, "Copy the page's path"));
    box.hidden = false;
  }

  // The page's text from the server, or {error}.
  async function readLooksPage() {
    let reply;
    let result;
    try {
      reply = await fetch(api("/api/looks-page"), { cache: "no-store", credentials: "omit", headers: keyed() });
      result = await reply.json();
    } catch (error) {
      return { error: "The request failed: " + error };
    }
    if (!reply.ok) {
      let error = "The server did not show the page: " + (result.error || reply.status);
      if (result.error === "not_a_page") {
        error += ". The server shows only a real file that wowlab wrote there, never one through a link (a symlink or junction).";
      }
      return { error: error };
    }
    if (!result || typeof result.page !== "string") return { error: "The server sent something this page does not know." };
    return { page: result.page };
  }

  async function writeLooks() {
    const seq = ++looks.seq;
    const button = byId("looks-write");
    const frame = byId("looks-frame");
    button.disabled = true;
    // A page an earlier press showed is hidden until this press shows its
    // own, so a failure is never drawn above an older page.
    frame.hidden = true;
    try {
      looksSay("Downloading the tables wowlab does not have yet and writing the looks page…", false);
      // Exit 1 with a report: the page was written, and some look files
      // are damaged (the CLI names them on stderr).
      const reply = await runJson(["looks", "page"], {}, true);
      if (seq !== looks.seq) return;
      const report = reply.data;
      if (!report || typeof report.path !== "string") {
        drawWhere(null);
        looksSay(reply.error ? shown(reply.error) : "wowlab looks page printed something this page does not know.", true);
        return;
      }
      drawWhere(report.path);
      const read = await readLooksPage();
      if (seq !== looks.seq) return;
      if (read.error) {
        looksSay(read.error, true);
        return;
      }
      frame.srcdoc = read.page;
      frame.hidden = false;
      const lines = [
        "Wrote the looks page for build " + visible(String(report.build)) + ": " +
          count(report.races, "race", "races") + ", " + count(report.views, "view", "views") + ", " +
          count(report.looks, "saved look", "saved looks") + ".",
      ];
      for (const remark of Array.isArray(report.remarks) ? report.remarks : []) lines.push(shown(String(remark)));
      if (reply.error) lines.push(shown(reply.error));
      looksSay(lines.join("\n"), Boolean(reply.error));
    } finally {
      if (seq === looks.seq) button.disabled = false;
    }
  }

  byId("looks-write").addEventListener("click", () => writeLooks());

  // ─── armory profiles (M22-11) ───
  // The crew player's panel (`bnet-crew-*`). Opening a player only
  // remembers the name: Show the saved profile runs `blizzard show` (what
  // earlier fetches saved; no request to the armory), and the Fetch button,
  // offered only when an API client is kept, runs `blizzard fetch`. Nothing
  // runs on a pick, a timer or at the start. Every word about the profile is
  // the report's, drawn as text; the portrait's address is shown as text in
  // the panel (the slot `bnet-crew-portrait` stays empty), and the Crew
  // panel never loads a portrait. The Character page's saved profile is
  // read below (M25-07); its portrait goes into the banner's mark (M25-03)
  // through `imageAddress(…, "portrait")`, `checkedImage` and `pointImage`.

  const bnetState = {
    crew: { name: null, params: null, seq: 0 },
  };

  function bnetSay(where, text, isError) {
    const node = byId("bnet-" + where + "-status");
    node.textContent = text;
    node.classList.toggle("error", Boolean(isError));
  }

  function clearBnet(where) {
    const state = bnetState[where];
    state.seq += 1;
    state.name = null;
    state.params = null;
    byId("bnet-" + where + "-show").disabled = true;
    byId("bnet-" + where + "-fetch").hidden = true;
    byId("bnet-" + where + "-lines").replaceChildren();
    byId("bnet-" + where + "-gear").replaceChildren();
    byId("bnet-" + where + "-portrait").hidden = true;
    bnetSay(where, "", false);
    if (where === "crew") clearCompare();
  }

  // Remembers who the panel is for; runs nothing. `name` is a character
  // folder or crew key (`First-Second`), sent as it is, as an argument.
  function bnetFor(where, name, params) {
    clearBnet(where);
    if (typeof name !== "string" || !name) return;
    const state = bnetState[where];
    state.name = name;
    state.params = Object.assign({}, params || {}, { name: name });
    byId("bnet-" + where + "-show").disabled = false;
    if (where === "crew") compareFor();
  }

  function bnetTime(value) {
    if (typeof value !== "string" || !/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}/.test(value)) return "time not known";
    return value.slice(0, 10) + " " + value.slice(11, 16) + " UTC";
  }

  // How one part was got: its fetch time, or why there is none.
  function bnetPartWords(state) {
    if (!state || typeof state !== "object") return "not fetched";
    if (state.status === "ok") {
      const earlier = state.from_earlier === true ? " (an earlier fetch; the last one did not get it)" : "";
      return "fetched " + bnetTime(state.fetched_at) + earlier;
    }
    const why = typeof state.detail === "string" && state.detail ? visible(state.detail) : "not fetched";
    return typeof state.fetched_at === "string" ? why + " (" + bnetTime(state.fetched_at) + ")" : why;
  }

  function bnetText(value) {
    return typeof value === "string" ? visible(value) : "";
  }

  function bnetNumber(value) {
    return typeof value === "number" && Number.isFinite(value) ? String(value) : "";
  }

  function drawBnet(where, report) {
    const lines = byId("bnet-" + where + "-lines");
    const gear = byId("bnet-" + where + "-gear");
    lines.replaceChildren();
    gear.replaceChildren();
    const configured = report.configured === true;
    byId("bnet-" + where + "-fetch").hidden = !configured;
    const p = report.profile && typeof report.profile === "object" ? report.profile : null;
    const who = bnetText(report.name);
    if (!p) {
      const none = "Nothing fetched from the armory for " + who + " yet.";
      bnetSay(where, configured ? none : none + " " + bnetText(report.setup), false);
      return;
    }
    bnetSay(where, configured ? "" : bnetText(report.setup), false);
    const add = (text) => lines.appendChild(make("li", text));
    const c = p.character && typeof p.character === "object" ? p.character : null;
    if (c) {
      const level = bnetNumber(c.level) ? "Level " + bnetNumber(c.level) + " " : "";
      const kind = [bnetText(c.race), bnetText(c.character_class)].filter((x) => x).join(" ");
      const spec = bnetText(c.active_spec) ? " (" + bnetText(c.active_spec) + ")" : "";
      const side = bnetText(c.faction) ? ", " + bnetText(c.faction) : "";
      const rules = bnetText(c.ruleset) ? "; ruleset: " + bnetText(c.ruleset) : "";
      add((level + kind + spec + side + rules).trim() + " · " + bnetPartWords(p.character_state));
      const avg = bnetNumber(c.average_item_level);
      const eq = bnetNumber(c.equipped_item_level);
      if (avg || eq) add("Item level: " + (avg || "?") + " average, " + (eq || "?") + " equipped");
    } else {
      add("Profile: " + bnetPartWords(p.character_state));
    }
    const g = p.guild && typeof p.guild === "object" ? p.guild : null;
    const guildName = g && bnetText(g.name) ? bnetText(g.name) : c ? bnetText(c.guild) : "";
    const members = g && bnetNumber(g.member_count) ? " (" + bnetNumber(g.member_count) + " members)" : "";
    add("Guild: " + (guildName ? guildName + members + " · " : "") + bnetPartWords(p.guild_state));
    const portrait = Array.isArray(p.portrait) ? p.portrait.filter((a) => a && typeof a.url === "string") : [];
    const item = make("li", "Portrait: ");
    if (portrait.length) {
      const url = make("span", bnetText(portrait[0].url));
      url.className = "bnet-url";
      item.appendChild(url);
      item.appendChild(make("span", " · " + bnetPartWords(p.portrait_state)));
    } else {
      item.appendChild(make("span", bnetPartWords(p.portrait_state)));
    }
    lines.appendChild(item);
    const items = Array.isArray(p.equipment) ? p.equipment.filter((i) => i && typeof i === "object") : [];
    add("Gear: " + (items.length ? items.length + " items · " : "") + bnetPartWords(p.equipment_state));
    for (const i of items) {
      const slot = bnetText(i.slot_name) || bnetText(i.slot) || "?";
      const name = bnetText(i.name) || bnetNumber(i.item_id) || "?";
      const facts = [bnetNumber(i.item_level) ? "item level " + bnetNumber(i.item_level) : "", bnetText(i.quality)]
        .filter((x) => x).join(", ");
      gear.appendChild(make("li", slot + ": " + name + (facts ? " (" + facts + ")" : "")));
    }
  }

  async function runBnet(where, verb) {
    const state = bnetState[where];
    if (!state.params) return;
    const seq = ++state.seq;
    const name = visible(state.name);
    const params = Object.assign({}, state.params);
    bnetSay(where, verb === "fetch" ? "Asking the armory for " + name + "…" : "Reading what was saved for " + name + "…", false);
    const reply = verb === "fetch"
      ? await runJson(["blizzard", "fetch"], params, true)
      : await runJson(["blizzard", "show"], params);
    if (seq !== state.seq) return;
    const report = reply.data;
    if (!report || typeof report !== "object" || typeof report.configured !== "boolean") {
      bnetSay(where, reply.error ? shown(reply.error) : "wowlab blizzard " + verb + " printed something this page does not know.", true);
      return;
    }
    drawBnet(where, report);
    if (reply.error) bnetSay(where, shown(reply.error), true);
  }

  byId("bnet-crew-show").addEventListener("click", () => runBnet("crew", "show"));
  byId("bnet-crew-fetch").addEventListener("click", () => runBnet("crew", "fetch"));

  // ─── gear against theirs (M25-33) ───
  // Compare gear runs `blizzard compare` on its click alone: the chosen
  // character of yours against the crew player, both from what earlier
  // fetches saved (no request to the armory). Your characters are the
  // Character page's list, the one picked there first; before that page
  // has listed them there is nothing to choose. Every word about an item is
  // the report's, drawn as text.
  const compare = { seq: 0 };
  const COMPARE_BADGE = { theirs: "They out-gear you", yours: "You out-gear them" };
  // The words the text output gives the other verdicts.
  const COMPARE_WORDS = { even: "even", mixed: "each ahead in something", unknown: "nothing to compare" };

  function clearCompare() {
    compare.seq += 1;
    byId("bnet-crew-compare-lines").replaceChildren();
    byId("bnet-crew-compare-slots").replaceChildren();
    bnetSay("crew-compare", "", false);
  }

  // Fills Your character from the Character page's list; runs nothing.
  function compareFor() {
    const select = byId("bnet-crew-you");
    const kept = select.value;
    select.replaceChildren();
    const picked = character.entry && hubStr(character.entry.label) ? character.entry.label : null;
    // Only characters of the crew book's game version: a profile is kept per game.
    const flavor = crew.report && hubStr(crew.report.flavor_folder) ? crew.report.flavor_folder : null;
    const same = (e) => !flavor || (hubStr(e.flavor) || character.flavor) === flavor;
    const labels = [...new Set(character.entries.filter((e) => readable(e) && hubStr(e.label) && same(e)).map((e) => e.label))];
    if (picked && labels.includes(picked)) {
      labels.splice(labels.indexOf(picked), 1);
      labels.unshift(picked);
    }
    for (const label of labels) {
      const option = make("option", visible(label));
      option.value = label;
      select.appendChild(option);
    }
    select.value = labels.includes(kept) ? kept : labels.length ? labels[0] : "";
    select.disabled = !labels.length;
    byId("bnet-crew-compare").disabled = !labels.length;
    if (!labels.length) bnetSay("crew-compare", "Open the Character page once to list your characters here.", false);
  }

  function compareNumber(value) {
    if (typeof value !== "number" || !Number.isFinite(value)) return "";
    return Number.isInteger(value) ? String(value) : value.toFixed(1);
  }

  function compareSigned(value) {
    const said = compareNumber(value);
    return said && value > 0 ? "+" + said : said;
  }

  // A stat's name: a trailing comma (some keys carry one) dropped, and
  // "(hidden)" after one the game's tooltip does not show.
  function compareStat(g) {
    const label = (bnetText(g.name) || bnetText(g.stat)).replace(/,+$/, "").trim();
    return g.hidden === true ? label + " (hidden)" : label;
  }

  // Stat gaps as "+3 Stamina, -40 Armor" (theirs less yours), eight at most.
  function compareGaps(gaps) {
    const rows = objects(gaps).filter((g) => typeof g.difference === "number");
    const said = rows.slice(0, 8).map((g) => compareSigned(g.difference) + " " + compareStat(g));
    return said.join(", ") + (rows.length > 8 ? " and " + (rows.length - 8) + " more" : "");
  }

  function compareItems(items) {
    const rows = objects(items);
    if (!rows.length) return "nothing";
    return rows.map((i) => bnetText(i.name) || (bnetNumber(i.item_id) ? "item " + bnetNumber(i.item_id) : "an item")).join(" and ");
  }

  function compareSlot(row) {
    const parts = ["you " + compareItems(row.yours) + ", they " + compareItems(row.theirs)];
    const mine = compareNumber(row.item_level_yours);
    const theirs = compareNumber(row.item_level_theirs);
    if (mine && theirs) parts.push("item level " + mine + " against " + theirs);
    const hands = (list) => (Array.isArray(list) ? list.map(compareNumber).filter((x) => x) : []);
    const dpsMine = hands(row.dps_yours);
    const dpsTheirs = hands(row.dps_theirs);
    if (dpsMine.length || dpsTheirs.length) {
      parts.push("damage per second by hand: yours " + (dpsMine.join(" and ") || "none") + ", theirs " +
        (dpsTheirs.join(" and ") || "none"));
    }
    const gaps = compareGaps(row.stats);
    if (gaps) parts.push("they have " + gaps);
    const verdict = typeof row.verdict === "string" ? row.verdict : "";
    const li = make("li", (bnetText(row.slot_name) || "A slot") + ": " + parts.join("; "));
    if (verdict === "theirs" || verdict === "yours") {
      li.className = "compare-" + verdict;
      const badge = make("span", COMPARE_BADGE[verdict]);
      badge.className = "badge badge-" + verdict;
      li.appendChild(badge);
    } else if (COMPARE_WORDS[verdict]) {
      li.appendChild(make("span", " (" + COMPARE_WORDS[verdict] + ")"));
    }
    return li;
  }

  function drawCompare(report) {
    const lines = byId("bnet-crew-compare-lines");
    const slots = byId("bnet-crew-compare-slots");
    const d = report.diff && typeof report.diff === "object" ? report.diff : null;
    if (!d) {
      const why = bnetText(report.absent);
      bnetSay("crew-compare", "Nothing compared" + (why ? ": " + why : "") + ".", false);
      return;
    }
    bnetSay("crew-compare", "", false);
    const add = (text) => lines.appendChild(make("li", text));
    const out = Array.isArray(d.outgeared) ? d.outgeared.filter((x) => typeof x === "string") : [];
    const counts = d.counts && typeof d.counts === "object" ? d.counts : {};
    const mixed = typeof counts.mixed === "number" && counts.mixed > 0 ? counts.mixed : 0;
    add((out.length
      ? "They out-gear you in " + plural(out.length, "slot", "slots") + ": " + out.map(visible).join(", ")
      : "They out-gear you in no slot") +
      (mixed ? "; " + plural(mixed, "slot is", "slots are") + " mixed (each ahead in something)" : "") + ".");
    const mine = bnetNumber(d.equipped_item_level_yours);
    const theirs = bnetNumber(d.equipped_item_level_theirs);
    if (mine || theirs) add("Equipped item level: yours " + (mine || "?") + ", theirs " + (theirs || "?"));
    const totals = compareGaps(d.totals);
    if (totals) add("All gear: they have " + totals);
    else if (d.stats_listed !== true) add("No stats are listed for either side's gear.");
    add("Your gear " + bnetPartWords(report.yours_gear) + "; theirs " + bnetPartWords(report.theirs_gear));
    for (const row of objects(d.slots)) slots.appendChild(compareSlot(row));
  }

  async function runCompare() {
    const state = bnetState.crew;
    const you = byId("bnet-crew-you").value;
    if (!state.params || typeof you !== "string" || !you) return;
    clearCompare();
    const seq = compare.seq;
    bnetSay("crew-compare", "Reading the saved gear of " + visible(you) + " and " + visible(state.name) + "…", false);
    const params = { yours: you, theirs: state.name };
    if (typeof state.params.flavor === "string") params.flavor = state.params.flavor;
    const reply = await runJson(["blizzard", "compare"], params);
    if (seq !== compare.seq) return;
    const report = reply.data;
    if (!report || typeof report !== "object" || typeof report.theirs !== "string") {
      bnetSay("crew-compare", reply.error ? shown(reply.error) : "wowlab printed something this page does not know.", true);
      return;
    }
    drawCompare(report);
    if (reply.error) bnetSay("crew-compare", shown(reply.error), true);
  }

  byId("bnet-crew-compare").addEventListener("click", () => runCompare());

  // ─── the character's saved armory profile (M25-07) ───
  // The Character page has no armory panel. Once the character's other
  // reads are done, `blizzard show` reads what earlier fetches saved (no
  // request to the armory); a saved portrait goes into the banner's mark
  // (M25-03), and when the saved gear differs from the files' one line
  // under the gear says so and opens to the slots. The Fetch button,
  // beside the profile links and shown only when an API client is kept,
  // runs `blizzard fetch` on its click alone. A kept character reads none.
  // `guild`: the guild line is the armory's (the record names none).
  const charBnet = { name: null, params: null, seq: 0, report: null, guild: false };

  function clearCharBnet() {
    charBnet.seq += 1;
    charBnet.name = null;
    charBnet.params = null;
    charBnet.report = null;
    charBnet.guild = false;
    byId("char-bnet").hidden = true;
    bnetSay("char", "", false);
    clearArmoryDiff();
    byId("char-armory-source").hidden = true;
    byId("char-armory-source-text").textContent = "";
  }

  // Remembers who the save is for; runs nothing.
  function charBnetFor(name, params) {
    clearCharBnet();
    if (typeof name !== "string" || !name) return;
    charBnet.name = name;
    charBnet.params = Object.assign({}, params || {}, { name: name });
  }

  // The last step of a pick: the saved profile, read once.
  async function loadCharBnet(entry, params, seq) {
    if (seq !== character.seq || !charBnet.params) return;
    await runCharBnet("show");
  }

  async function runCharBnet(verb) {
    if (!charBnet.params) return;
    const seq = ++charBnet.seq;
    const params = Object.assign({}, charBnet.params);
    if (verb === "fetch") bnetSay("char", "Asking the armory for " + visible(charBnet.name) + "…", false);
    const reply = verb === "fetch"
      ? await runJson(["blizzard", "fetch"], params, true)
      : await runJson(["blizzard", "show"], params);
    if (seq !== charBnet.seq) return;
    const report = reply.data;
    if (!report || typeof report !== "object" || typeof report.configured !== "boolean") {
      // A failed read of the save says so only beside Fetch; the page is whole without it.
      if (verb === "fetch") {
        bnetSay("char", reply.error ? shown(reply.error) : "wowlab blizzard fetch printed something this page does not know.", true);
      }
      return;
    }
    charBnet.report = report;
    drawCharBnet(report);
    if (reply.error) bnetSay("char", shown(reply.error), true);
    else if (verb === "fetch") bnetSay("char", "", false);
  }

  function drawCharBnet(report) {
    byId("char-bnet").hidden = report.configured !== true;
    const p = report.profile && typeof report.profile === "object" ? report.profile : null;
    if (p) artPortrait(p);
    drawArmoryDiff(p);
    drawArmorySource(report);
    drawArmoryGuild(p);
  }

  // The guild line from the armory's save, only when the record names no
  // guild (its own line, with the armory link, is drawn from `char gear`).
  // Plain text: the page builds no address.
  function drawArmoryGuild(p) {
    if (charBnet.guild) {
      byId("char-guild-text").textContent = "";
      byId("char-guild").hidden = true;
      charBnet.guild = false;
    }
    if (!p || !byId("char-guild").hidden) return;
    const name = bnetText(charObj(p.guild).name) || bnetText(charObj(p.character).guild);
    if (!name) return;
    // A save with no guild written after the fetch may mean the character
    // left it: say so rather than name the guild as current.
    const gear = character.gear;
    byId("char-guild-text").textContent = gear && partOlder(p.guild_state, gear)
      ? name + " (the armory showed this guild before your last save, which names none; no link)"
      : name + " (from the armory's save, " + bnetPartWords(p.guild_state) + "; no link)";
    byId("char-guild").hidden = false;
    charBnet.guild = true;
  }

  // The armory's line in Where this comes from (`char-armory-source`, whose
  // static words name the site and say it may lag): when each part was
  // fetched, or that nothing was, with the report's words on how to set up
  // fetching when no API client is kept.
  function drawArmorySource(report) {
    const p = report.profile && typeof report.profile === "object" ? report.profile : null;
    let words = p
      ? "profile " + bnetPartWords(p.character_state) + "; gear " + bnetPartWords(p.equipment_state) +
        "; portrait " + bnetPartWords(p.portrait_state) + "; guild " + bnetPartWords(p.guild_state) + "."
      : "nothing fetched yet.";
    if (report.configured !== true && bnetText(report.setup)) words += " " + bnetText(report.setup);
    byId("char-armory-source-text").textContent = words;
    byId("char-armory-source").hidden = false;
  }

  // ─── the armory's gear against the files' (M25-07) ───
  // Compared by item id only, so the page holds no slot table (a different
  // suffix or enchant of the same item is not a difference; the page says
  // so beside the slots). An item on one side that the other side does not
  // hold is left over; a left-over on each side is paired first when the
  // armory's slot type and the report's slot name are the same letters and
  // digits, then within a family (the same with digits dropped, main and
  // off hand one family), so two rings swapped and one changed are one
  // change. Each pair, and each item left alone, is one changed slot.
  const slotKey = (text) => (typeof text === "string" ? text.toLowerCase().replace(/[^a-z0-9]/g, "") : "");
  const slotFamily = (text) => {
    const key = slotKey(text).replace(/[0-9]/g, "");
    return key === "mainhand" || key === "offhand" ? "hand" : key;
  };
  // An armory item's slot keys: its type, then its name (the type may be a
  // word the report's slot table does not use, "BODY" for the shirt).
  const armoryKeys = (i) => [slotKey(i.slot), slotKey(i.slot_name)].filter((k) => k !== "");
  const armoryFamilies = (i) => [slotFamily(i.slot), slotFamily(i.slot_name)].filter((k) => k !== "");

  function clearArmoryDiff() {
    byId("char-armory-diff").hidden = true;
    byId("char-armory-diff").open = false;
    byId("char-armory-diff-line").textContent = "";
    byId("char-armory-diff-slots").replaceChildren();
  }

  // Moves the first item of `rest` that `same` matches out of it.
  function takeMatch(rest, same) {
    const at = rest.findIndex(same);
    return at >= 0 ? rest.splice(at, 1)[0] : null;
  }

  // The changed slots, each { armory, files } (either may be null); null
  // when there is nothing to compare.
  function armoryDiff(profile, gear) {
    if (!profile || !gear) return null;
    const theirs = objects(profile.equipment).filter((i) => typeof i.item_id === "number");
    const ours = objects(gear.slots).filter((s) => typeof s.item_id === "number");
    if (!theirs.length) return null;
    const count = (rows) => {
      const held = new Map();
      for (const r of rows) held.set(r.item_id, (held.get(r.item_id) || 0) + 1);
      return held;
    };
    const only = (rows, other) => {
      const left = count(other);
      return rows.filter((r) => {
        const n = left.get(r.item_id) || 0;
        if (n > 0) left.set(r.item_id, n - 1);
        return n === 0;
      });
    };
    const armoryOnly = only(theirs, ours);
    const filesOnly = only(ours, theirs);
    const pairs = [];
    const alone = [];
    for (const a of armoryOnly) {
      const keys = armoryKeys(a);
      const f = takeMatch(filesOnly, (x) => keys.includes(slotKey(x.slot_name)));
      if (f) pairs.push({ armory: a, files: f });
      else alone.push(a);
    }
    const out = pairs.slice();
    for (const a of alone) {
      const families = armoryFamilies(a);
      const f = takeMatch(filesOnly, (x) => families.includes(slotFamily(x.slot_name)));
      out.push({ armory: a, files: f });
    }
    for (const f of filesOnly) out.push({ armory: null, files: f });
    return out;
  }

  function armoryItemWords(i) {
    const name = bnetText(i.name) || "item " + bnetNumber(i.item_id);
    return bnetNumber(i.item_level) ? name + " (item level " + bnetNumber(i.item_level) + ")" : name;
  }

  function filesItemWords(s) {
    const name = hubStr(s.name) ? visible(s.name) : "item " + s.item_id;
    return hubNum(s.item_level) !== null ? name + " (item level " + s.item_level + ")" : name;
  }

  // Whether the armory's gear was fetched before the character file was
  // last written (both times known).
  function armoryOlder(profile, gear) {
    return partOlder(profile.equipment_state, gear);
  }

  // Whether one part of a saved fetch is older than the character file.
  function partOlder(part, gear) {
    const state = charObj(part);
    const fetched = typeof state.fetched_at === "string" ? Date.parse(state.fetched_at) : NaN;
    const written = hubNum(gear.mtime_ns);
    return Number.isFinite(fetched) && written !== null && fetched < written / 1e6;
  }

  // One changed slot in words. A side says "nothing" only when that slot is
  // empty there; an item the other side holds elsewhere is "not on the
  // armory" or "not in your last save".
  function armorySlotWords(d, gear, profile) {
    if (d.armory && d.files) {
      const moved = !armoryKeys(d.armory).includes(slotKey(d.files.slot_name));
      const where = moved && bnetText(d.armory.slot_name) ? " (its " + bnetText(d.armory.slot_name) + ")" : "";
      return visible(d.files.slot_name || "A slot") + ": the armory shows " + armoryItemWords(d.armory) + where +
        "; your last save, " + filesItemWords(d.files);
    }
    if (d.armory) {
      const keys = armoryKeys(d.armory);
      const empty = objects(gear.empty_slots).some((e) => keys.includes(slotKey(e.slot_name)));
      const slot = bnetText(d.armory.slot_name) || bnetText(d.armory.slot) || "A slot";
      return slot + ": the armory shows " + armoryItemWords(d.armory) +
        (empty ? "; your last save, nothing" : "; not in your last save");
    }
    const key = slotKey(d.files.slot_name);
    const held = key !== "" && objects(profile.equipment).some((i) => armoryKeys(i).includes(key));
    const slot = hubStr(d.files.slot_name) ? visible(d.files.slot_name) : "A slot";
    return slot + ": " + (held ? "not on the armory" : "the armory shows nothing") + "; your last save, " +
      filesItemWords(d.files);
  }

  // The line after the summary's static words, which name the site.
  function drawArmoryDiff(profile) {
    clearArmoryDiff();
    const gear = character.gear;
    const slots = armoryDiff(profile, gear);
    if (!slots || !slots.length) return;
    const when = bnetPartWords(profile.equipment_state);
    const older = armoryOlder(profile, gear) ? ", from a fetch made before your last save" : "";
    byId("char-armory-diff-line").textContent =
      "shows " + plural(slots.length, "slot", "slots") + " different from your last save" + older + " (" + when + ")";
    const list = byId("char-armory-diff-slots");
    for (const d of slots) list.appendChild(make("li", armorySlotWords(d, gear, profile)));
    byId("char-armory-diff").hidden = false;
  }

  byId("bnet-char-fetch").addEventListener("click", () => runCharBnet("fetch"));

  // ─── the account hub (M17-01, §19 CW-1; M25-01) ───
  // The home tab: one run of `char list --summary --json`, which reads
  // every flavor folder whatever the header's flavor says, feeds the cards
  // (the roster) and "Where this comes from": one line per source, the
  // file's path as copyable text and when the page read it. The cards are
  // the roster; there is no table (M25-01). Every value is the report's.
  // Nothing here edits anything.

  const hub = {
    asked: null, // the one `char list --summary` run; asked again after a failure
    report: null, // its CharSummaryReport
    note: "", // what the run said on stderr when it exited with an error
    readAt: null, // when the page got the report, in nanoseconds since the epoch
  };
  const NOT_RECORDED = "not recorded";

  // The roster's status line is the cards' own.
  function hubSay(text, isError) {
    cardsSay(text, isError);
  }

  const hubNum = (v) => (typeof v === "number" && Number.isFinite(v) ? v : null);
  const hubStr = (v) => (typeof v === "string" && v !== "" ? v : null);

  const recorded = (row) => row.state === "recorded";

  // Runs one part of the page. When it throws, or the promise it returns
  // fails, the error goes in that part's own line and nothing else stops.
  function drawFailed(error) {
    return "This part of the page could not be drawn: " + shown(String(error));
  }

  function alone(sayIn, draw) {
    const failed = (error) => sayIn(drawFailed(error), true);
    try {
      const done = draw();
      if (done && typeof done.then === "function") done.then(undefined, failed);
    } catch (error) {
      failed(error);
    }
  }

  function loadHub() {
    if (!hub.asked) {
      const asked = (async () => {
        hubSay("Reading every character's lab-addon file…", false);
        const reply = await runJson(["char", "list"], { summary: true }, true, true);
        const report = reply.data;
        if (!report || !Array.isArray(report.rows)) {
          hub.asked = null;
          hubSay(reply.error ? shown(reply.error) : "wowlab char list printed something this page does not know.", true);
          return;
        }
        hub.readAt = Date.now() * 1e6;
        hub.report = {
          rows: report.rows.filter(
            (r) => r && typeof r === "object" && typeof r.label === "string" && typeof r.account === "string" &&
              typeof r.realm_folder === "string",
          ),
          // A backup's record of a folder with no lab record (M18-11).
          held: Array.isArray(report.records_in_backups) ? objects(report.records_in_backups) : [],
          // The flavor folders, for the Addons view's reads (M22-16).
          flavors: objects(report.flavors).map((f) => f.folder).filter((f) => typeof f === "string" && f !== ""),
        };
        hub.note = reply.error ? shown(reply.error) : "";
        // Each part fails on its own: an error in one is said in its own
        // line, and the others, and the rest of the page, still load.
        alone(hubSay, () => takeVersions(report));
        alone(cardsSay, () => takeHome(report));
        alone(hubSay, () => drawRoster());
        // A character page drawn before this report came gets its card's
        // professions and name now.
        alone(charSay, () => drawCharHeader());
        alone(backupSay, () => takeBackups(report));
        alone(patchDaySay, () => takePatchDay(report));
        // The cards' gains are read once the patch-day reads are done, one
        // run at a time, so the page never holds more of the server's run
        // slots than before.
        // The desired-state card (M25-37) reads after the gains, so it
        // takes no run slot of its own while they run.
        alone(cardsSay, async () => {
          try {
            await takeGains(report);
          } finally {
            await takeHomeState();
          }
        });
      })();
      hub.asked = asked;
    }
    return hub.asked;
  }

  // One source line: the character, its file's path from the game folder
  // (the report's path, under its flavor folder) with a Copy button, and
  // when the game wrote the file (its modification time: the character's
  // last logout or /reload). A file wowlab could not read says so. The
  // page's own read time is said once, above the list.
  function rosterSource(row) {
    const path = hubStr(row.flavor) ? row.flavor + "/" + row.file : row.file;
    return sourceLine(cardName(row), "path from your game folder", path, row.mtime_ns, !recorded(row));
  }

  // One line of a source list (M25-01; the character page's, M25-07): who,
  // where (`place`), the path with a Copy button, and when it was written.
  function sourceLine(name, place, path, mtimeNs, unread) {
    const item = make("li");
    item.className = "roster-source";
    item.appendChild(make("span", name + ", " + place + ": "));
    item.appendChild(make("code", shown(path)));
    item.appendChild(copyButton(path, "Copy the path of " + name + "'s file"));
    const parts = [];
    if (hubNum(mtimeNs) !== null) parts.push("written " + localTime(mtimeNs) + " (last logout or /reload)");
    if (unread) parts.push("could not be read");
    if (parts.length) item.appendChild(make("span", " " + parts.join("; ")));
    return item;
  }

  // "Where this comes from": every file a card was read from, newest first,
  // then each card a backup holds. A folder with no lab record has no file
  // to name. With no character folder at all, or a run that exited with an
  // error, the status line says so.
  function drawRoster() {
    const rows = hub.report.rows.filter((r) => r.state !== "no_lab_record" && hubStr(r.file));
    const lines = cardOrder(rows).map(rosterSource);
    for (const row of keptRows()) lines.push(make("li", cardName(row) + ": " + keptWords(row)));
    byId("roster-sources").replaceChildren(...lines);
    byId("roster-read").textContent = "Read " + localTime(hub.readAt) + ".";
    if (!hub.report.rows.length) {
      hubSay(hub.note || "wowlab char list found no character folder. Run wowlab char list in a terminal for what to do.", Boolean(hub.note));
    } else if (hub.note) {
      hubSay(hub.note, true);
    }
  }

  // Opens the Character tab on `row`: the header's flavor moves to the
  // row's (with several flavors), and the picker takes that character once
  // its list is read. Focus goes to the picker, which names it. When the
  // tab's list does not hold that character (the header could not move to
  // its flavor), the status says so; no other character stands in for it.
  async function openCharacter(row) {
    const token = ++character.opening;
    await runFlavor.ready;
    if (token !== character.opening) return;
    const flavor = hubStr(row.flavor);
    const want = { flavor: flavor, account: row.account, realm_folder: row.realm_folder, label: row.label };
    character.want = want;
    if (flavor && runFlavor.picked && flavor !== runFlavor.picked) switchRunFlavor(flavor);
    showTab("character");
    const opened = ++character.opening;
    await loadCharacters();
    character.want = null;
    // Another tab, pick or open came while the list was read: it wins.
    if (opened !== character.opening || tabShown !== "character") return;
    const at = character.entries.findIndex((e) => readable(e) && isWanted(e, want));
    if (at < 0) {
      // A list that could not be read has said so already.
      if (character.asked) {
        character.note =
          visible(String(row.label)) + (flavor ? " (" + visible(flavor) + ")" : "") +
          " is not in this tab's list of characters, so it was not opened: the tab is reading another flavor.";
        charNote();
      }
    } else if (byId("char-picker").value !== String(at)) {
      // The list was read before: pick the character in it.
      byId("char-picker").value = String(at);
      pickCharacter(character.entries[at]);
    }
    byId("char-picker").focus();
  }

  // ─── tabs ───
  // The header's five sections (M18-03), each a group of views: Characters (the
  // table of every character and the character page), Backups, Addons,
  // Keybinds (its own view since M25-19: the keyboard map, the macros and
  // the changes) and Advanced (Explorer, Gaps, Commands, Looks). A section with more than one view has its own row of
  // tabs. `showTab` shows one view and marks its section and its tab.
  const SECTIONS = {
    characters: ["account", "character", "crew", "lookup"],
    backups: ["backups"],
    addons: ["addons"],
    keybinds: ["keybinds"],
    live: ["live"],
    advanced: ["explorer", "gaps", "commands", "looks"],
  };
  // The views with a tab, in their order; the first is shown when the page opens.
  const TABS = ["account", "character", "crew", "lookup", "explorer", "gaps", "commands", "looks"];
  // Every view's element. Keybinds and the character page share the
  // character picked (`pickCharacter`), each with its own picker.
  const VIEWS = ["account", "character", "crew", "lookup", "backups", "addons", "live", "explorer", "gaps", "commands", "looks", "keybinds"];
  // The view each section showed last, so going back to it lands there.
  const sectionShown = { characters: "account", advanced: "explorer" };

  function sectionOf(name) {
    for (const section of Object.keys(SECTIONS)) {
      if (SECTIONS[section].includes(name)) return section;
    }
    return "characters";
  }

  function showTab(name) {
    tabShown = name;
    if (name !== "character") character.opening += 1;
    const section = sectionOf(name);
    sectionShown[section] = name;
    for (const which of Object.keys(SECTIONS)) {
      const on = which === section;
      byId("sec-" + which).setAttribute("aria-selected", on ? "true" : "false");
    }
    byId("characters-tabs").hidden = section !== "characters";
    byId("advanced-tabs").hidden = section !== "advanced";
    for (const which of TABS) {
      const on = which === name;
      byId("tab-" + which).setAttribute("aria-selected", on ? "true" : "false");
    }
    const keys = name === "keybinds";
    for (const which of VIEWS) byId(which + "-view").hidden = which !== name;
    if (name === "account" || name === "backups" || name === "addons") {
      // A run from the Commands tab may have changed the store or the
      // install since the report was read (M17-04): read it again.
      if (backup.stale && !backup.busy) {
        backup.stale = false;
        hub.asked = null;
      }
      loadHub();
    }
    if (name === "addons") alone(sourcesSay, () => loadSources());
    if (name === "addons") alone(crashesSay, () => loadCrashes());
    if (name === "gaps") loadGaps();
    if (name === "crew") loadCrew();
    if (name === "lookup") byId("lookup-query").focus();
    if (name === "live") startLive();
    else stopLive();
    if (name === "character") artPaint();
    if (name === "character" || keys) {
      const listed = loadCharacters();
      if (keys) listed.then(() => kbFillPicker());
      if (keys && character.kept) {
        listed.then(() => {
          if (character.kept) leaveKept();
        });
      } else if (keys && character.entry && character.params && character.done === character.seq) {
        // The pick's reads are done and did not ask for the keys (M25-07).
        keysIfShown(character.entry, character.params, character.seq);
      }
    }
  }
  for (const section of Object.keys(SECTIONS)) {
    byId("sec-" + section).addEventListener("click", () =>
      showTab(sectionShown[section] || SECTIONS[section][0]));
  }
  for (const which of TABS) byId("tab-" + which).addEventListener("click", () => showTab(which));
  byId("char-back").addEventListener("click", () => {
    showTab("account");
    byId("tab-account").focus();
  });

  // ─── other players' profile links (M21-05) ───
  // The Crew tab's player panel and the Spy panel's player show the profile
  // links Python built for the player (`links` of a `crew show --json`
  // player or a `spy show --json` row): the armory, the Journey Companion
  // and Raider.IO. Each goes into its own static link of page.html (each
  // opens in a new tab, `rel="noopener noreferrer"`) only when
  // `outsideAddress` passes it for the site that link is for; the site the
  // report names is never trusted. A link with no address, or one that does
  // not pass, is a line of text saying why, through `visible()`. The page
  // builds no address and requests nothing from any of the sites.
  const PLAYER_PROFILE_SLOTS = [
    { link: "armory_character", site: "blizzard", slot: "armory", label: "Armory" },
    { link: "journey", site: "journey", slot: "journey", label: "Journey Companion" },
    { link: "raiderio", site: "raiderio", slot: "raiderio", label: "Raider.IO" },
  ];

  // `panel` is "crew" or "spy": the prefix of the panel's static ids.
  function clearPlayerProfiles(panel) {
    for (const slot of PLAYER_PROFILE_SLOTS) {
      const link = byId(panel + "-profile-" + slot.slot);
      link.removeAttribute("href");
      link.hidden = true;
    }
    byId(panel + "-profiles").hidden = true;
    byId(panel + "-profiles-why").replaceChildren();
    byId(panel + "-profiles-why").hidden = true;
  }

  function drawPlayerProfiles(panel, given) {
    clearPlayerProfiles(panel);
    const made = Array.isArray(given) ? given.filter((l) => l && typeof l === "object") : [];
    if (made.length === 0) return;
    const why = [];
    let any = false;
    for (const slot of PLAYER_PROFILE_SLOTS) {
      const one = made.find((l) => l.link === slot.link);
      if (!one) continue;
      const checked = typeof one.url === "string" ? outsideAddress(one.url, slot.site) : null;
      if (checked !== null) {
        const profile = byId(panel + "-profile-" + slot.slot);
        pointLink(profile, checked);
        profile.hidden = false;
        any = true;
      } else if (typeof one.url === "string") {
        why.push(slot.label + ": no link: its address is not one this page links to");
      } else {
        why.push(slot.label + ": no link: " + visible(typeof one.why === "string" ? one.why : "not said"));
      }
    }
    byId(panel + "-profiles").hidden = !any;
    const list = byId(panel + "-profiles-why");
    list.replaceChildren(...why.map((line) => make("li", line)));
    list.hidden = why.length === 0;
  }

  // ─── Seen by Spy (M22-01) ───

  // What the Spy addon saved, from `spy list --json`: its search, filters
  // and order are the command's own options, so the matching and the order
  // are Python's. A row opens what `spy show --json` prints (its `lines`),
  // sent the row's key as an argument. Read only: nothing here writes.
  // Every name, guild and place is other people's text: it reaches the page
  // only as text, through `visible()`, never in an attribute, a class or an
  // id, and the page builds no link or address from it. A player's profile
  // links are addresses Python built (M21-05), drawn by `drawPlayerProfiles`.
  const spySeen = { listSeq: 0, showSeq: 0, searchTimer: null, read: false };
  const SPY_FILTER = [["", "Everyone"], ["enemies", "Enemies"], ["kos", "Kill on sight"]];
  const SPY_SORT = [["last", "Last seen, newest first"], ["name", "By name"], ["level", "Highest level first"]];
  const SPY_COLUMNS = ["Player", "Who", "Guild", "Last seen", "Place Spy last recorded", "Seen by"];
  fillSelect(byId("spy-filter"), SPY_FILTER);
  fillSelect(byId("spy-sort"), SPY_SORT);

  function spySay(text, isError) {
    const node = byId("spy-status");
    announce(node, text, Boolean(isError));
    node.classList.toggle("error", Boolean(isError));
  }

  function spyParams() {
    const params = {};
    const search = byId("spy-search").value;
    if (search.trim() !== "") params.search = search;
    const filter = byId("spy-filter").value;
    if (filter === "enemies") params.enemies = true;
    if (filter === "kos") params.kos_only = true;
    params.sort = byId("spy-sort").value || "last";
    return params;
  }

  function spyWho(p) {
    const level = hubNum(p.level);
    const parts = [
      level === null ? null : "level " + level + (p.is_guess === true ? "?" : ""),
      hubStr(p.race) ? visible(p.race) : null,
      crewClass(p.class_token),
    ].filter(Boolean);
    const side = hubStr(p.faction) ? visible(p.faction) : null;
    const enemy = p.is_enemy === true ? "hostile when Spy last looked" : null;
    const marks = [p.kos === true ? "kill on sight" : null, p.ignored === true ? "ignored" : null];
    return [parts.join(" "), side, enemy, ...marks].filter(Boolean).join(", ") || NOT_RECORDED;
  }

  function spyWhere(p) {
    const zone = hubStr(p.zone) ? visible(p.zone) : "";
    const sub = hubStr(p.sub_zone) ? visible(p.sub_zone) : "";
    return [zone, sub].filter(Boolean).join(": ") || NOT_RECORDED;
  }

  function spySeenBy(p) {
    const source = p.source && typeof p.source === "object" ? p.source : {};
    const character = hubStr(source.character) ? source.character : "";
    return character ? visible(character.split("/").pop()) : NOT_RECORDED;
  }

  function spyRow(p) {
    const tr = make("tr");
    tr.className = "hub-row";
    const name = make("td");
    const open = make("button", visible(p.key));
    open.type = "button";
    open.className = "hub-open";
    open.title = "Show everything Spy saved about this player";
    name.appendChild(open);
    tr.appendChild(name);
    const cells = [
      spyWho(p),
      hubStr(p.guild) ? visible(p.guild) : "none",
      crewDay(p.time) || NOT_RECORDED,
      spyWhere(p),
      spySeenBy(p),
    ];
    for (const text of cells) tr.appendChild(make("td", text));
    tr.addEventListener("click", () => openSpyPlayer(p.key));
    return tr;
  }

  async function loadSpy() {
    const seq = ++spySeen.listSeq;
    spySay("Reading Spy's saved data…", false);
    const reply = await runJson(["spy", "list"], spyParams(), true);
    if (seq !== spySeen.listSeq) return;
    const report = reply.data;
    const box = byId("spy-table");
    const warnings = byId("spy-warnings");
    if (!report || typeof report !== "object" || !Array.isArray(report.players) || typeof report.words !== "string") {
      box.replaceChildren();
      box.hidden = true;
      warnings.replaceChildren();
      warnings.hidden = true;
      spySay(reply.error ? shown(reply.error) : "Spy's list came back in a shape this page does not know.", true);
      return;
    }
    spySeen.read = true;
    // The version warnings and the caveat on shared rows, then the standing
    // notes under the panel, as the command gives them.
    const said = [...(Array.isArray(report.warnings) ? report.warnings : []), report.caveat]
      .filter((w) => typeof w === "string");
    warnings.replaceChildren(...said.map((w) => make("li", visible(w))));
    warnings.hidden = said.length === 0;
    byId("spy-notes").replaceChildren(...(Array.isArray(report.notes) ? report.notes : [])
      .filter((n) => typeof n === "string").map((n) => make("li", visible(n))));
    const players = report.players.filter((p) => p && typeof p.key === "string");
    const total = hubNum(report.total);
    if (players.length === 0) {
      box.replaceChildren();
      box.hidden = true;
      if (reply.error) spySay(shown(reply.error), true);
      else spySay(total ? "No row matches." : visible(report.words), false);
      return;
    }
    const table = make("table");
    table.className = "char-table hub crew";
    const caption = make("caption", "Players Spy saw");
    caption.className = "unseen";
    table.appendChild(caption);
    const head = make("thead");
    const tr = make("tr");
    for (const label of SPY_COLUMNS) {
      const th = make("th", label);
      th.scope = "col";
      tr.appendChild(th);
    }
    head.appendChild(tr);
    table.appendChild(head);
    const body = make("tbody");
    for (const p of players) body.appendChild(spyRow(p));
    table.appendChild(body);
    box.replaceChildren(table);
    box.hidden = false;
    const n = players.length;
    const all = total === null ? n : total;
    if (reply.error) {
      spySay(shown(reply.error), true);
    } else {
      // `total` counts rows, one per character that saw a player, as the
      // command's own match line does.
      spySay(n === all ? visible(report.words) : "Showing " + n + " of " + pluralWord(all, " row") + ".", false);
    }
  }

  async function openSpyPlayer(key) {
    const seq = ++spySeen.showSeq;
    byId("spy-player").hidden = false;
    byId("spy-player-title").textContent = visible(key);
    clearPlayerProfiles("spy");
    const lines = byId("spy-player-lines");
    lines.replaceChildren(make("li", "Reading…"));
    const reply = await runJson(["spy", "show"], { name: key }, true);
    if (seq !== spySeen.showSeq) return;
    const report = reply.data;
    const said = report && Array.isArray(report.lines) ? report.lines.filter((l) => typeof l === "string") : null;
    if (!said) {
      lines.replaceChildren(make("li", reply.error ? shown(reply.error) : "This player's entry came back in a shape this page does not know."));
      return;
    }
    lines.replaceChildren(...said.map((line) => make("li", visible(line.trim()))));
    drawPlayerProfiles("spy", spyProfileLinks(report));
    byId("spy-player-title").focus();
  }

  // The profile links of the player `spy show` read (M21-05): those of its
  // first row (each row is one character's sighting of the same player, so
  // every row carries the same links); none when Spy kept no row of theirs.
  function spyProfileLinks(report) {
    const rows = Array.isArray(report.players) ? report.players.filter((p) => p && typeof p === "object") : [];
    return rows.length > 0 ? rows[0].links : null;
  }

  function spyAgain() {
    if (spySeen.read) loadSpy();
  }

  byId("spy-show").addEventListener("click", () => loadSpy());
  byId("spy-filter").addEventListener("change", () => spyAgain());
  byId("spy-sort").addEventListener("change", () => spyAgain());
  byId("spy-search").addEventListener("input", () => {
    if (spySeen.searchTimer !== null) clearTimeout(spySeen.searchTimer);
    spySeen.searchTimer = setTimeout(() => {
      spySeen.searchTimer = null;
      spyAgain();
    }, 300);
  });

  // ─── the Live view (M22-05) ───
  // For a second screen while the game runs. While the view is shown (and
  // the browser tab is not hidden) it asks the server every few seconds
  // (`GET /api/live`, the interval the server gives): the newest time of
  // the SavedVariables, which the game writes at /reload and logout, and
  // the newest combat log with its count of zone lines and arena end lines.
  // When one of those changed, it runs `live recap --json` and draws its
  // `lines`: the match's, up to the first empty line, then the session's.
  // The server reads the files; the page reads only the server. Zone,
  // file and player names are text from the machine: textContent only.
  const liveState = {
    timer: null, // the next poll
    seq: 0, // bumped when the view closes, so a late reply draws nothing
    seen: null, // what the last poll saw, as one string
    running: false, // a recap run in progress
    again: false, // something changed while it ran: run it once more
    seconds: 3,
    started: false, // whether the view is polling
    card: null, // the match the card shows, so a new one slides in
    match: null, // the recap's match on the card, for its Practice button (M25-14)
  };

  function liveKey(watch) {
    const saved = watch.saved || {};
    const log = watch.log || {};
    return [watch.flavor_folder, saved.newest_ns, log.name, log.zone_changes, log.match_ends].join("|");
  }

  function liveWatchWords(watch) {
    const parts = [];
    const log = watch.log;
    if (log) {
      let where = "the log has not named a place yet";
      if (typeof log.zone === "string" && log.zone) {
        where = "the log last showed " + visible(log.zone);
        if (typeof log.zone_at === "number") where += " (at " + new Date(log.zone_at * 1000).toLocaleTimeString() + ")";
      }
      parts.push("Combat log: " + visible(String(log.name)) + "; " + where);
    } else {
      parts.push("No combat log yet: type /combatlog in game to start one");
    }
    const saved = watch.saved || {};
    if (typeof saved.newest_ns === "number") {
      parts.push("last save " + new Date(saved.newest_ns / 1e6).toLocaleString());
    }
    parts.push("checked " + new Date().toLocaleTimeString() + " in " + Math.max(1, Math.round(watch.cost_us / 1000)) + " ms");
    // M22-22: when the game's map table was not read, the open world is told
    // by the zone line alone; the server says so in its own words.
    const mapWords = typeof watch.map_words === "string" && watch.map_words ? " " + visible(watch.map_words) : "";
    return parts.join(" · ") + "." + mapWords;
  }

  // The match card (M25-10): `match` of the recap as a banner, the place,
  // your line and one row per opponent, each with what the crew book holds
  // of them (`crew`, null for one not in it). A class icon only where one of
  // your characters of that class has the game folder's own icon ready,
  // else the class's name; the card slides in when a new match arrives
  // (none with reduced motion).
  function liveIcon(token) {
    for (const c of art.chars) {
      const s = c.classFile && c.classFile.toUpperCase() === token.toUpperCase() && c.own ? c.own.get("class_icon") : null;
      if (s && artAddress(s)) return s;
    }
    return null;
  }

  function liveFoe(o) {
    const li = make("li");
    const facts = o.crew && typeof o.crew === "object" ? o.crew : null;
    const token = facts ? hubStr(facts.class_token) : null;
    const pic = token ? liveIcon(token) : null;
    const icon = make("span", pic ? undefined : crewClass(token) || "?");
    icon.className = pic ? "live-icon live-pic" : "live-icon";
    if (pic) artInto(icon, pic);
    li.appendChild(icon);
    const name = make(facts ? "button" : "span", visible(String(o.key)));
    if (facts) {
      name.type = "button";
      name.className = "hub-open";
      name.title = "Open this player in Crew";
      name.addEventListener("click", () => {
        crew.outside = o.key;
        showTab("crew");
        openCrewPlayer(o.key);
      });
    }
    li.appendChild(name);
    const how = [facts ? [pic && crewClass(token), hubStr(facts.race) && visible(facts.race)].filter(Boolean).join(" ") : ""];
    how.push(plural(o.hits, "hit", "hits"));
    if (o.killed_by_you === true) how.push("you killed them");
    if (o.killed_you === true) how.push("they killed you");
    if (facts) {
      const won = hubNum(facts.faced_won);
      how.push(hubNum(facts.faced) ? plural(facts.faced, "match", "matches") + " against you kept by wowlab (as of your last save)" +
        (won === null ? "" : ", your side won " + won) : "no match against you kept by wowlab");
    }
    li.appendChild(make("span", how.filter(Boolean).join(" · ")));
    const badges = facts ? [[facts.nemesis, "Nemesis", " badge-nemesis"], [facts.rival, "Rival team", " badge-rival"]] : [[true, "Not in your crew book", ""]];
    for (const [on, text, kind] of badges) {
      if (on !== true) continue;
      const badge = make("span", text);
      badge.className = "badge" + kind;
      li.appendChild(badge);
    }
    return li;
  }

  const LIVE_BOOK = {
    off: "the crew book is turned off (turn it on in game with /wowlab crew on)",
    not_turned_on: "the crew book is not turned on (turn it on in game with /wowlab crew on)",
    unreadable: "the crew book could not be read",
    missing: "no crew book was found",
  };
  const LIVE_FROM = { log: " (from the combat log)", crew_book: " (from the crew book)" };

  function liveCard(data) {
    const m = data && data.match && typeof data.match === "object" ? data.match : null;
    const card = byId("live-card");
    card.hidden = !m;
    liveStrip(data);
    // M25-14: the match opens on the Practice tab as a window on its log,
    // from its start to its last line; with no line but its zone line
    // (the log was off) there is nothing to read.
    liveState.match = m;
    byId("live-practice").hidden = !(m && typeof m.log === "string" && typeof m.start === "number" &&
      typeof m.end === "number" && m.logged !== 0);
    if (!m) return;
    const result = m.result === "won" || m.result === "lost" ? m.result : "open";
    const key = [m.log, m.start, m.zone].join("|");
    card.className = "live-card live-" + result;
    if (key !== liveState.card) {
      liveState.card = key;
      // A new match slides in, unless the system asks for less motion.
      const still = typeof matchMedia === "function" && matchMedia("(prefers-reduced-motion: reduce)").matches;
      if (!still && typeof card.animate === "function") card.animate([{ opacity: 0, transform: "translateY(8px)" }, { opacity: 1, transform: "none" }], 400);
    }
    const kind = m.arena === true ? "Arena" : m.unknown_map === true ? "A place the game's map table does not hold" : "Match";
    const said = result !== "open" ? result + (LIVE_FROM[m.result_from] || "") : m.over === true ? "result not known" : "no end in the log yet";
    byId("live-banner").textContent = kind + ": " + said;
    // Why there is no result: the text output's own line, from the report.
    const why = byId("live-result");
    why.textContent = result === "open" && typeof data.result_words === "string" ? visible(data.result_words) : "";
    why.hidden = !why.textContent;
    byId("live-where").textContent = typeof m.zone === "string" && m.zone ? visible(m.zone) : "A place the log did not name";
    byId("live-you").textContent = typeof m.killing_blows === "number" && typeof m.deaths === "number"
      ? "You: " + m.killing_blows + " killing blows, " + m.deaths + " deaths"
      : "You: not known, the combat log was off";
    const words = byId("live-crew-words");
    words.textContent = typeof data.crew_words === "string" ? visible(data.crew_words) : "";
    words.hidden = !words.textContent;
    byId("live-foes").replaceChildren(...objects(m.opponents).map(liveFoe));
  }

  // The session strip: the crew book's matches since your earlier save,
  // won and lost, and each nemesis among the players met then; or why
  // they were not counted.
  function liveStrip(data) {
    const s = data && data.session && typeof data.session === "object" ? data.session : null;
    byId("live-strip").hidden = !s;
    if (!s) return;
    let items;
    if (typeof s.since_ns !== "number") {
      items = ["Matches not counted: " + (typeof s.not_compared === "string" ? visible(s.not_compared) : "no earlier save to compare with")];
    } else if (data.crew_book !== "on") {
      items = ["Matches not counted: " + (LIVE_BOOK[data.crew_book] || LIVE_BOOK.missing)];
    } else {
      const games = objects(s.matches);
      items = [plural(games.length, "match", "matches"),
        games.filter((g) => g.won === true).length + " won", games.filter((g) => g.won === false).length + " lost"];
      for (const o of objects(s.opponents)) {
        if (o.crew && o.crew.nemesis === true) items.push("Nemesis met: " + visible(String(o.key)));
      }
    }
    byId("live-strip-items").replaceChildren(...items.map((t) => make("li", t)));
  }

  async function liveRecap() {
    if (liveState.running) {
      liveState.again = true;
      return;
    }
    liveState.running = true;
    const seq = liveState.seq;
    announce(byId("live-status"), "Reading the latest match and your last save…", false);
    try {
      const got = await runJson(["live", "recap"], {});
      if (seq !== liveState.seq) return;
      if (got.error && !got.data) {
        announce(byId("live-status"), got.error, true);
        return;
      }
      const lines = Array.isArray(got.data.lines) ? got.data.lines.map((l) => String(l)) : [];
      const cut = lines.indexOf("");
      const match = cut < 0 ? lines : lines.slice(0, cut);
      const session = cut < 0 ? [] : lines.slice(cut + 1);
      byId("live-match-lines").replaceChildren(...match.map((l) => make("li", visible(l))));
      byId("live-session-lines").replaceChildren(...session.map((l) => make("li", visible(l))));
      liveCard(got.data);
      announce(byId("live-status"), "Read at " + new Date().toLocaleTimeString() + ".", false);
    } finally {
      liveState.running = false;
      // Asked again while it ran, or the view was left and opened again
      // meanwhile (this run's reply was dropped): read once more while the
      // view is open, so what it shows is never left behind.
      if (liveState.started && (liveState.again || seq !== liveState.seq)) {
        liveState.again = false;
        liveRecap();
      }
    }
  }

  async function livePoll() {
    const seq = liveState.seq;
    liveState.timer = null;
    if (!document.hidden) {
      let reply;
      let body;
      try {
        await runFlavor.ready;
        const query = runFlavor.picked ? "?flavor=" + encodeURIComponent(runFlavor.picked) : "";
        reply = await fetch(api("/api/live") + query, { cache: "no-store", credentials: "omit", headers: keyed() });
        body = await reply.json();
      } catch (error) {
        body = null;
      }
      if (seq !== liveState.seq) return;
      if (!reply || !reply.ok || !body) {
        announce(byId("live-watch"), "wowlab could not check your game folder: " + ((body && body.error) || "no answer") + ".", true);
      } else if (!body.found) {
        announce(byId("live-watch"), String(body.words || "wowlab found no game folder to watch."), true);
      } else {
        if (typeof body.poll_seconds === "number" && body.poll_seconds >= 1) liveState.seconds = body.poll_seconds;
        announce(byId("live-watch"), liveWatchWords(body.watch), false);
        const key = liveKey(body.watch);
        if (key !== liveState.seen) {
          liveState.seen = key;
          liveRecap();
        }
      }
    }
    if (seq === liveState.seq) liveState.timer = setTimeout(livePoll, liveState.seconds * 1000);
  }

  function startLive() {
    if (liveState.timer !== null || liveState.started) return;
    liveState.started = true;
    livePoll();
  }

  function stopLive() {
    if (!liveState.started) return;
    liveState.started = false;
    liveState.seq += 1;
    liveState.seen = null;
    liveState.again = false;
    if (liveState.timer !== null) clearTimeout(liveState.timer);
    liveState.timer = null;
  }

  // ─── the crew book (M19-06, docs/LAB_PLAN.md §20.4) ───
  // The players the lab-addon's crew book keeps, from `crew list --json`:
  // its search, rating filter and order are the command's own options, so
  // the matching and the order are Python's, and every change reads the
  // list again. A row opens what `crew show` prints (its `lines`). Rating,
  // note and forget go through the confirm step like every other write:
  // the plan run first, Confirm only with the server's one-time token, sent
  // back with the plan's own command and parameters; the server adds
  // `--yes` and the `--expect` pin it read from the plan. Each is sent the
  // player's stored key exactly as `crew list --json` gave it, as an
  // argument, which the server puts after `--`. Every name, realm, guild,
  // note and instance name is other people's text: it reaches the page
  // only as text, through `visible()`, never in an attribute, a class or
  // an id, and the page builds no link or address from it. A player's
  // profile links are addresses Python built (M21-05), drawn by
  // `drawPlayerProfiles`; a player a match or fight names opens their panel.

  const crew = {
    report: null, // the CrewReport the table was drawn from
    listSeq: 0, // the latest list read; an earlier one draws nothing
    showSeq: 0, // the latest player opened
    actSeq: 0, // the latest plan or confirmed run
    matchSeq: 0, // the latest match history read
    world: false, // whether the history on show is the open-world fights (M20-18)
    scanSeq: 0, // the latest combat-log read (M20-18)
    mapsFlavor: "", // the flavor whose map table a read said is missing (M22-22)
    key: null, // the stored key of the player shown
    outside: null, // the player opened from outside the list (Live): kept when a filter hides them
    pending: null, // the plan Confirm would run: { command, params, token }
    sendSeq: 0, // the latest send plan or confirmed run (M22-04)
    sendPending: null, // the send plan Confirm would run: { params, token }
    pricesSeq: 0, // the latest Trade-channel prices read (M22-12)
    searchTimer: null,
    // The Matches filter just changed (M22-03): the next read sends no order,
    // so the command uses that view's own, and the Order box then shows it.
    viewOrder: false,
    offset: 0, // the page's first player, by `crew list --offset` (M25-09)
    everyone: false, // whether those seen once are listed too
  };
  // One page of the book at a time (M25-09): `crew list` pages, so the page
  // never reads the whole book; by default only those met twice or more,
  // or rated, noted or marked.
  const CREW_PAGE = 100;
  const CREW_CLASSES = [["", "Every class"], ...("Warrior Paladin Hunter Rogue Priest Death_Knight Shaman Mage Warlock " +
    "Monk Druid Demon_Hunter Evoker").split(" ").map((w) => [w.replace("_", "").toUpperCase(), w.replace("_", " ")])];
  const CREW_RATED = [["", "Everyone"], ["good", "Rated good"], ["bad", "Rated bad"], ["any", "Rated either way"]];
  const CREW_SORT = [
    ["last", "Last grouped, newest first"], ["met", "Most groups first"], ["name", "By name"],
    ["faced", "Most matches against you first"], ["allied", "Most matches with you first"],
    ["world", "Latest open-world fight first"],
    ["deaths", "Most killed by them"], ["team_losses", "Most team losses to them"],
    ["spy", "Latest seen by Spy first"],
    ["meetings", "Most met first"], ["seen", "Last seen, newest first"], ["record", "Most fights first"],
  ];
  // `crew list --faced` and `--allied` (M20-09): players met in a match.
  // `crew list --world` (M20-18): players met in the open world, from a combat log.
  // `crew list --nemeses` and `--rivals` (M22-03): your nemeses (by killing
  // blows), and rival teams (by battleground and arena results).
  // `crew list --spy` (M22-02): players the Spy addon saw.
  const CREW_PVP = [
    ["", "Everyone"], ["faced", "Against you in a match"], ["allied", "With you in a match"],
    ["world", "Met in the open world"], ["nemeses", "Your nemeses"], ["rivals", "Rival teams"],
    ["spy", "Seen by Spy"],
  ];
  const CREW_RATE = [["good", "good"], ["bad", "bad"], ["none", "none (take it away)"]];
  const CREW_COLUMNS = [
    "Player", "Class", "Record against them", "Groups", "Last grouped", "Last instance", "Your rating", "Your note",
    "Last seen by Spy",
  ];

  function fillSelect(select, choices) {
    select.replaceChildren();
    for (const [value, text] of choices) {
      const option = make("option", text);
      option.value = value;
      select.appendChild(option);
    }
    select.value = choices[0][0];
  }
  fillSelect(byId("crew-rated"), CREW_RATED);
  fillSelect(byId("crew-sort"), CREW_SORT);
  fillSelect(byId("crew-pvp"), CREW_PVP);
  fillSelect(byId("crew-class"), CREW_CLASSES);
  fillSelect(byId("crew-rate-value"), CREW_RATE);

  function crewSay(text, isError) {
    const node = byId("crew-status");
    announce(node, text, Boolean(isError));
    node.classList.toggle("error", Boolean(isError));
  }

  function crewActSay(text, isError) {
    const node = byId("crew-act-status");
    announce(node, text, Boolean(isError));
    node.classList.toggle("error", Boolean(isError));
  }

  // The book the list read: its game account and flavor folder, so a show or
  // a change acts on that book and no other.
  function crewParams(extra) {
    const params = {};
    const report = crew.report;
    if (report && hubStr(report.account)) params.account = report.account;
    if (report && hubStr(report.flavor_folder)) params.flavor = report.flavor_folder;
    return Object.assign(params, extra);
  }

  function crewDay(seconds) {
    return typeof seconds === "number" && Number.isFinite(seconds) ? playedDay(seconds * 1e9) : null;
  }

  // A class token as words: "MAGE" as "Mage", and the two-word classes as
  // the class list names them.
  function crewClass(token) {
    const text = hubStr(token);
    if (!text) return null;
    if (Object.prototype.hasOwnProperty.call(TWO_WORD_CLASSES, text)) return TWO_WORD_CLASSES[text];
    return visible(text.charAt(0).toUpperCase() + text.slice(1).toLowerCase());
  }

  // The record against them (M22-03), as `crew list --json` adds it up,
  // its two parts apart: killing blows each way, then team results; "none"
  // with no fight kept.
  function crewRecord(record) {
    const r = record && typeof record === "object" ? record : {};
    const fights = hubNum(r.fights);
    if (fights === null || fights === 0) return "none";
    const me = r.personal && typeof r.personal === "object" ? r.personal : {};
    const team = r.team && typeof r.team === "object" ? r.team : {};
    return pluralWord(fights, " fight") +
      "; they killed you " + (hubNum(me.deaths) || 0) + ", you killed them " + (hubNum(me.kills) || 0) +
      "; team won " + (hubNum(team.wins) || 0) + ", lost " + (hubNum(team.losses) || 0);
  }

  // What the Spy addon saw (M22-02), from `crew list --json`'s `spy`: when
  // it last saw them and the place it recorded (where your character
  // stood), as the command gave them; "never" for a player Spy never saw.
  function crewSpySeen(p) {
    const seen = p.spy && typeof p.spy === "object" ? p.spy : null;
    if (!seen) return "not in Spy's data";
    const day = crewDay(seen.last_seen);
    if (!day) return "in Spy's data, no sighting kept";
    // The place is where your character was when Spy last placed them,
    // which can be older than the date: said apart.
    const place = [seen.zone, seen.sub_zone].filter((x) => hubStr(x)).map((x) => visible(x)).join(", ");
    return place ? day + "; you were in " + place + " when Spy last placed them" : day;
  }

  // A player only Spy saw has no class from the crew book: Spy's, said as
  // Spy's, a level Spy only guessed marked as a guess.
  function crewSpyWho(p) {
    const seen = p.spy && typeof p.spy === "object" ? p.spy : null;
    if (!seen) return "";
    const level = hubNum(seen.level);
    const said = level === null ? null : "level " + level + (seen.level_guessed === true ? " (a guess)" : "");
    const who = [crewClass(seen.class_token), said].filter(Boolean).join(", ");
    return who ? who + ", as Spy saw them" : "";
  }

  function crewCells(p) {
    const level = hubNum(p.level);
    const klass = crewClass(p.class_token);
    // The specialization of their latest match (M20-12), when a scoreboard gave one.
    const spec = hubStr(p.spec) ? visible(p.spec) : null;
    const who = [klass, level === null ? null : "level " + level, spec].filter(Boolean).join(", ");
    const met = hubNum(p.met);
    return [
      who || crewSpyWho(p) || NOT_RECORDED,
      crewRecord(p.record),
      met === null ? NOT_RECORDED : String(met),
      crewDay(p.last) || NOT_RECORDED,
      hubStr(p.where) ? visible(p.where) : "none",
      hubStr(p.rating) ? visible(p.rating) : "none",
      hubStr(p.note) ? visible(p.note) : "none",
      crewSpySeen(p),
    ];
  }

  function crewRow(p) {
    const tr = make("tr");
    tr.className = "hub-row";
    const name = make("td");
    // The name is a button, so a keyboard reaches the row; a click anywhere
    // on the row opens the player too.
    // The same character under other names (M20-12): the names, as text,
    // after the stored key the button opens.
    const others = Array.isArray(p.also_known_as) ? p.also_known_as.filter((k) => typeof k === "string") : [];
    const also = others.length > 0 ? " (also seen as " + others.map((k) => visible(k)).join(", ") + ")" : "";
    const open = make("button", visible(p.key) + also);
    open.type = "button";
    open.className = "hub-open";
    open.title = "Show everything the crew book keeps about this player";
    // A portrait only where a saved armory profile holds one (M22-10).
    if (typeof p.portrait === "string") name.appendChild(picture(p.portrait, "portrait"));
    name.appendChild(open);
    // The two badges (M22-03), each Python's verdict, never the page's:
    // Nemesis from killing blows, Rival team from match results.
    const record = p.record && typeof p.record === "object" ? p.record : {};
    if (record.personal && record.personal.nemesis === true) {
      const badge = make("span", "Nemesis");
      badge.className = "badge badge-nemesis";
      name.appendChild(badge);
    }
    if (record.team && record.team.rival === true) {
      const badge = make("span", "Rival team");
      badge.className = "badge badge-rival";
      name.appendChild(badge);
    }
    // Spy's kill-on-sight mark (M22-02), Spy's own, as the command gave it.
    if (p.spy && typeof p.spy === "object" && p.spy.kos === true) {
      const badge = make("span", "Kill on sight");
      badge.className = "badge badge-kos";
      name.appendChild(badge);
    }
    tr.appendChild(name);
    for (const text of crewCells(p)) tr.appendChild(make("td", text));
    tr.addEventListener("click", () => openCrewPlayer(p.key));
    return tr;
  }

  function drawCrew() {
    const report = crew.report;
    const on = report.state !== "not_turned_on";
    drawCrewSides();
    byId("crew-words").textContent = visible(hubStr(report.words) || "");
    const keeps = visible(hubStr(report.keeps) || "");
    byId("crew-keeps").textContent = keeps;
    // Never turned on: what turning it on would keep, under how to.
    byId("crew-offer").textContent = on ? "" : keeps;
    byId("crew-offer").hidden = on || !keeps;
    const notes = byId("crew-notes");
    notes.replaceChildren(...(Array.isArray(report.notes) ? report.notes : [])
      .filter((n) => typeof n === "string").map((n) => make("li", visible(n))));
    byId("crew-tools").hidden = !on;
    byId("crew-send").hidden = !on;
    drawCrewHeld(on ? report.sync : null);
    // The nemeses and rival-team views say the rule they apply, in Python's
    // words (M22-03).
    const rule = byId("crew-rule");
    const rules = [];
    if (report.nemeses === true) rules.push(hubStr(report.nemesis_rule) || "");
    if (report.rivals === true) rules.push(hubStr(report.rival_rule) || "");
    rule.textContent = on ? visible(rules.filter(Boolean).join(" ")) : "";
    rule.hidden = !rule.textContent;
    const box = byId("crew-table");
    const players = Array.isArray(report.players) ? report.players.filter((p) => p && typeof p.key === "string") : [];
    const unread = Array.isArray(report.unread) ? report.unread.filter((u) => u && typeof u.key === "string") : [];
    const list = byId("crew-unread");
    list.replaceChildren(...unread.map((u) =>
      make("li", "Could not be read: " + visible(u.key) + ": " + visible(String(u.reason || "")))));
    list.hidden = unread.length === 0;
    if (!on || players.length === 0) {
      box.replaceChildren();
      box.hidden = true;
      const total = hubNum(report.total) || 0;
      crewSay(on && total > unread.length ? "No player matches." : "", false);
      return;
    }
    box.hidden = false;
    const table = make("table");
    table.className = "char-table hub crew";
    const caption = make("caption", "Players in the crew book");
    caption.className = "unseen";
    table.appendChild(caption);
    const head = make("thead");
    const tr = make("tr");
    for (const label of CREW_COLUMNS) {
      const th = make("th", label);
      th.scope = "col";
      tr.appendChild(th);
    }
    head.appendChild(tr);
    table.appendChild(head);
    const body = make("tbody");
    for (const p of players) body.appendChild(crewRow(p));
    table.appendChild(body);
    box.replaceChildren(table);
    const total = hubNum(report.total);
    const n = players.length;
    const all = total === null ? n : total - unread.length;
    const matched = hubNum(report.matched) || 0;
    const at = (hubNum(report.offset) || 0) + 1;
    crewSay(matched > n ? "Players " + grouped(at) + " to " + grouped(at + n - 1) + " of " + grouped(matched) + "." :
      n === all ? pluralWord(n, " player") + "." : "Showing " + n + " of " + pluralWord(all, " player") + ".", false);
  }

  // Previous and Next, and "Seen once (N)", which lists those too (M25-09).
  function drawCrewPages(report) {
    const n = report && Array.isArray(report.players) ? report.players.length : 0;
    const at = report ? hubNum(report.offset) || 0 : 0;
    const below = report ? hubNum(report.below_min_met) || 0 : 0;
    const once = byId("crew-seen-once");
    byId("crew-prev").hidden = at === 0;
    byId("crew-next").hidden = !report || at + n >= (hubNum(report.matched) || 0);
    once.textContent = crew.everyone ? "Hide those seen once" : "Seen once (" + grouped(below) + ")";
    once.hidden = !report || (!crew.everyone && below === 0);
    byId("crew-pages").hidden = n === 0;
  }

  // "Fetch portraits for this page" (owner, 2026-12-06): on that click only,
  // one `blizzard fetch` per player the page lists, with the player's own
  // API client; `blizzard status` first, which asks the armory nothing, so
  // without a client nothing is asked. Then the page is read again: a
  // portrait is the one `crew list` gives from a saved profile, and a fetch
  // that was refused or found no profile leaves its row as it was.
  async function crewPortraits() {
    const report = crew.report;
    const keys = (report && Array.isArray(report.players) ? report.players : [])
      .filter((p) => p && typeof p.key === "string").map((p) => p.key);
    const button = byId("crew-portraits");
    if (!keys.length || button.disabled) return;
    // Off from the click on, so a second click starts no second run.
    button.disabled = true;
    try {
      const status = (await runJson(["blizzard", "status"], {}, false, true)).data;
      if (!status || status.configured !== true) {
        crewSay(hubStr(status && status.setup) ? visible(status.setup) : "No API client for the armory is kept, so nothing was asked.", true);
        return;
      }
      const flavor = hubStr(report.flavor_folder) ? { flavor: report.flavor_folder } : {};
      let got = 0;
      let asked = 0;
      let skipped = 0;
      let stopped = null;
      for (const key of keys) {
        // Another page, filter or flavor: the rest of this page is not asked for.
        if (crew.report !== report) break;
        crewSay("Asking the armory for " + visible(key) + " (" + (asked + skipped + 1) + " of " + keys.length + ")…", false);
        const reply = await runJson(["blizzard", "fetch"], Object.assign({ name: key }, flavor), true);
        const data = reply.data && typeof reply.data === "object" ? reply.data : null;
        // A profile report (`configured`, even with no profile: no such
        // character) goes on to the next. A name the armory's addresses cannot
        // take (`BnetNameError`) is skipped. Any other error object, or no
        // report at all (the client refused, the armory asked to slow down,
        // could not be reached or answered the profile with a server error,
        // M25-52), stops the run.
        if (data && typeof data.configured === "boolean") {
          asked += 1;
          if (!reply.error) got += 1;
        } else if (data && data.kind === "BnetNameError") {
          skipped += 1;
        } else {
          asked += 1;
          stopped = reply.error ? shown(reply.error) : "wowlab blizzard fetch ended without a report.";
          break;
        }
      }
      if (crew.report !== report) return;
      await loadCrew();
      const said = "Asked the armory for " + pluralWord(asked, " player") + " on this page; " + got + " answered." +
        (skipped ? " Not asked, as the armory's addresses cannot take the name: " + skipped + "." : "");
      crewSay(stopped === null ? said : said + " Stopped there: " + stopped, stopped !== null);
    } finally {
      button.disabled = false;
    }
  }
  byId("crew-portraits").addEventListener("click", () => crewPortraits());

  function crewPage(offset, everyone) {
    crew.offset = Math.max(0, offset);
    crew.everyone = everyone;
    loadCrew();
  }
  byId("crew-prev").addEventListener("click", () => crewPage(crew.offset - CREW_PAGE, crew.everyone));
  byId("crew-next").addEventListener("click", () => crewPage(crew.offset + ((crew.report && crew.report.players) || []).length, crew.everyone));
  byId("crew-seen-once").addEventListener("click", () => crewPage(0, !crew.everyone));

  function crewFilters() {
    const params = {};
    const search = byId("crew-search").value;
    if (search.trim() !== "") params.search = search;
    const rated = byId("crew-rated").value;
    if (rated) params.rated = rated;
    if (!crew.viewOrder) params.sort = byId("crew-sort").value || "last";
    // The match filters (M20-09): each the command's own option, sent only
    // when set, so the matching is Python's.
    const pvp = byId("crew-pvp").value;
    if (pvp === "faced") params.faced = true;
    if (pvp === "allied") params.allied = true;
    if (pvp === "world") params.world = true;
    if (pvp === "nemeses") params.nemeses = true;
    if (pvp === "rivals") params.rivals = true;
    if (pvp === "spy") params.spied = true; // `--spy`, by the command's parameter name
    const map = byId("crew-map").value;
    if (map.trim() !== "") params.map_text = map;
    // One date filter (M25-52 (g), owner 2026-12-07): last seen anywhere.
    const seen = byId("crew-seen-since").value;
    if (seen) params.seen_since = seen;
    const klass = byId("crew-class").value;
    if (klass) params.class_text = klass;
    for (const k of ["min_level", "max_level"]) {
      const level = parseInt(byId("crew-" + k.replace("_", "-")).value, 10);
      if (level > 0) params[k] = level;
    }
    return params;
  }

  async function loadCrew() {
    const seq = ++crew.listSeq;
    crewSay("Reading the crew book…", false);
    // `no_links` (M21-05): the list draws no profile link, so it asks for
    // none, which keeps a long list's report small; the player opened
    // gets theirs from crew show.
    const page = { limit: CREW_PAGE, no_links: true };
    if (crew.offset > 0) page.offset = crew.offset;
    if (!crew.everyone) page.min_met = 2;
    const reply = await runJson(["crew", "list"], Object.assign(crewFilters(), page));
    if (seq !== crew.listSeq) return;
    const report = reply.data;
    // A page emptied by a forget: back to the first.
    if (report && crew.offset > 0 && Array.isArray(report.players) && !report.players.length) return crewPage(0, crew.everyone);
    drawCrewPages(report && typeof report.state === "string" && report.state !== "not_turned_on" ? report : null);
    if (!report || typeof report !== "object" || typeof report.state !== "string") {
      crew.report = null;
      byId("crew-table").replaceChildren();
      byId("crew-table").hidden = true;
      byId("crew-tools").hidden = true;
      byId("crew-send").hidden = true;
      drawCrewHeld(null);
      drawCrewSides();
      byId("crew-words").textContent = "";
      byId("crew-offer").hidden = true;
      crewSay(reply.error ? shown(reply.error) : "The crew book's list came back in a shape this page does not know.", true);
      return;
    }
    crew.report = report;
    // The Order box shows the order the command used (M22-03).
    crew.viewOrder = false;
    if (CREW_SORT.some(([value]) => value === report.sort)) byId("crew-sort").value = report.sort;
    drawCrew();
    crewArt();
    // A history on show is read again: a forget or a sync may have changed it.
    if (!byId("crew-matches").hidden) showCrewMatches(false, crew.world);
    // The player shown is gone from the list (forgotten, or filtered out):
    // the panel goes too.
    if (crew.key !== null && crew.key !== crew.outside && !(report.players || []).some((p) => p && p.key === crew.key)) closeCrewPlayer();
  }

  byId("crew-search").addEventListener("input", () => {
    if (crew.searchTimer !== null) clearTimeout(crew.searchTimer);
    crew.searchTimer = setTimeout(() => {
      crew.searchTimer = null;
      crewPage(0, crew.everyone);
    }, 300);
  });
  for (const id of ["rated", "sort", "seen-since", "class", "min-level", "max-level"]) {
    byId("crew-" + id).addEventListener("change", () => crewPage(0, crew.everyone));
  }
  byId("crew-pvp").addEventListener("change", () => {
    crew.viewOrder = true;
    crewPage(0, crew.everyone);
  });
  byId("crew-map").addEventListener("input", () => {
    if (crew.searchTimer !== null) clearTimeout(crew.searchTimer);
    crew.searchTimer = setTimeout(() => {
      crew.searchTimer = null;
      crewPage(0, crew.everyone);
    }, 300);
  });

  // The match history (M20-09): what `crew matches` prints, line by line,
  // for the whole book (`key` null) or for one player by stored key, sent as
  // it is. Each line is the command's own text, shown through `visible()`.
  // With `world`, `crew matches --world` (M20-18): the open-world fights.
  async function readCrewMatches(key, world) {
    // No profile links (M21-05): a player listed here opens their own panel.
    const extra = key === null ? { no_links: true } : { name: key, no_links: true };
    if (world) extra.world = true;
    const reply = await runJson(["crew", "matches"], crewParams(extra));
    const report = reply.data;
    const lines = report && Array.isArray(report.lines) ? report.lines.filter((l) => typeof l === "string") : null;
    if (!lines || typeof report.words !== "string") {
      return { error: reply.error ? shown(reply.error) : "The match history came back in a shape this page does not know." };
    }
    return {
      words: visible(report.words),
      lines: lines.map((line) => make("li", visible(line.trim()))),
      people: crewPeople(report.profiles),
    };
  }

  // The players the listed matches or fights name (M21-05), from the
  // report's `profiles`: a button each, by stored key, that opens their
  // panel with their profile links.
  function crewPeople(profiles) {
    const keys = Array.isArray(profiles) ? profiles.filter((p) => p && typeof p.key === "string").map((p) => p.key) : [];
    return keys.map((key) => {
      const item = make("li");
      item.appendChild(crewOpen(key));
      return item;
    });
  }

  function drawCrewPeople(people) {
    const list = byId("crew-matches-people");
    list.replaceChildren(...(people || []));
    list.hidden = list.children.length === 0;
    byId("crew-matches-people-words").hidden = list.hidden;
  }

  async function showCrewMatches(focus, world) {
    const seq = ++crew.matchSeq;
    crew.world = Boolean(world);
    const box = byId("crew-matches");
    box.hidden = false;
    byId("crew-matches-title").textContent = crew.world ? "Open-world fights" : "Match history";
    byId("crew-matches-words").textContent = crew.world ? "Reading the open-world fights…" : "Reading the match history…";
    byId("crew-matches-lines").replaceChildren();
    drawCrewPeople(null);
    const got = await readCrewMatches(null, crew.world);
    if (seq !== crew.matchSeq) return;
    byId("crew-matches-words").textContent = got.error || got.words;
    byId("crew-matches-lines").replaceChildren(...(got.lines || []));
    drawCrewPeople(got.people);
    if (focus) byId("crew-matches-title").focus();
  }

  async function showPlayerMatches() {
    const key = crew.key;
    if (key === null) return;
    const seq = crew.showSeq;
    const words = byId("crew-player-matches-words");
    const list = byId("crew-player-matches");
    words.hidden = false;
    words.textContent = "Reading their matches…";
    list.replaceChildren();
    list.hidden = true;
    const got = await readCrewMatches(key, false);
    if (seq !== crew.showSeq || crew.key !== key) return;
    words.textContent = got.error || got.words;
    list.replaceChildren(...(got.lines || []));
    list.hidden = !got.lines || got.lines.length === 0;
  }

  // A crew player's whispers, group invites and Trade-channel lines
  // (M22-12), from `crew show --json`'s `messages`, newest first. Every text
  // is another player's (or your own) and is drawn only as text, with its
  // control and format characters shown as codes (`make`, `visible`).
  const MESSAGES_SHOWN = 20;
  // At most this many Trade lines are drawn, as `crew prices` sends.
  const PRICES_SHOWN = 500;
  function crewWhen(seconds) {
    const day = crewDay(seconds);
    if (!day) return NOT_RECORDED;
    const time = new Date(seconds * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
    return day + " " + time;
  }

  function crewMoney(copper) {
    const c = hubNum(copper);
    if (c === null || c <= 0) return null;
    const gold = Math.floor(c / 10000);
    const silver = Math.floor((c % 10000) / 100);
    const rest = c % 100;
    const parts = [];
    if (gold) parts.push(gold.toLocaleString() + "g");
    if (silver) parts.push(silver + "s");
    if (rest || !parts.length) parts.push(rest + "c");
    return parts.join(" ");
  }

  function crewAsked(asked) {
    const parts = (Array.isArray(asked) ? asked : [])
      .filter((a) => a && hubStr(a.item_name) && crewMoney(a.copper))
      .map((a) => visible(a.item_name) + " " + crewMoney(a.copper));
    return parts.length ? "asks " + parts.join(", ") : "names no price";
  }

  function drawCrewMessages(messages) {
    const m = messages && typeof messages === "object" ? messages : {};
    const whispers = Array.isArray(m.whispers) ? m.whispers.filter((w) => w && typeof w.text === "string") : [];
    const invites = Array.isArray(m.invites) ? m.invites.filter((i) => i && typeof i === "object") : [];
    const trades = Array.isArray(m.trades) ? m.trades.filter((t) => t && typeof t.text === "string") : [];
    const items = [];
    for (const w of whispers.slice(0, MESSAGES_SHOWN)) {
      const who = w.dir === "out" ? "You wrote" : "They wrote";
      items.push(make("li", crewWhen(w.at) + ", whisper. " + who + ": " + visible(w.text)));
    }
    for (const i of invites.slice(0, MESSAGES_SHOWN)) {
      items.push(make("li", crewWhen(i.at) + ", they invited you to a group."));
    }
    for (const t of trades.slice(0, MESSAGES_SHOWN)) {
      const times = hubNum(t.times);
      const again = times !== null && times > 1 ? " (said " + times + " times)" : "";
      items.push(make("li", crewWhen(t.last_at) + ", Trade channel" + again + ": " + visible(t.text) + " (" + crewAsked(t.asked) + ")"));
    }
    const counts = [
      pluralWord(hubNum(m.whispers_total) || 0, " whisper"),
      pluralWord(hubNum(m.invites_total) || 0, " group invite"),
      pluralWord(hubNum(m.trades_total) || 0, " Trade-channel line"),
    ];
    byId("crew-messages-words").textContent = items.length
      ? "wowlab keeps " + counts.join(", ") + " of theirs, newest first."
      : "No whispers, group invites or Trade-channel lines of theirs are kept. The crew book keeps them only while their switches were on in the game (/wowlab crew whispers on, invites on, trade on).";
    byId("crew-messages-lines").replaceChildren(...items);
    byId("crew-messages").hidden = false;
  }

  function clearCrewMessages() {
    byId("crew-messages").hidden = true;
    byId("crew-messages-words").textContent = "";
    byId("crew-messages-lines").replaceChildren();
  }

  // `crew prices` (M22-12): the prices Trade-channel lines asked for the
  // items they linked, newest first, one line per item; an item's name or
  // number narrows it. The lines are other players' text, drawn as text.
  async function showCrewPrices() {
    const seq = ++crew.pricesSeq;
    const box = byId("crew-prices");
    box.hidden = false;
    const words = byId("crew-prices-words");
    const list = byId("crew-prices-lines");
    words.textContent = "Reading the Trade-channel prices…";
    list.replaceChildren();
    const item = byId("crew-prices-item").value.trim();
    const reply = await runJson(["crew", "prices"], crewParams(item ? { item: item } : {}));
    if (seq !== crew.pricesSeq) return;
    const report = reply.data;
    if (!report || !Array.isArray(report.rows) || !Array.isArray(report.lines)) {
      words.textContent = reply.error ? shown(reply.error) : "The prices came back in a shape this page does not know.";
      return;
    }
    // One entry per Trade line (its text once), each naming the price of
    // each of its items; at most PRICES_SHOWN, as the command sends.
    const lines = report.lines.slice(0, PRICES_SHOWN).filter((l) => l && typeof l.text === "string");
    const rows = report.rows.filter((r) => r && hubStr(r.item_name) && hubNum(r.line) !== null);
    const priced = rows.filter((r) => crewMoney(r.copper));
    const kept = hubNum(report.lines_kept) || 0;
    const matched = hubNum(report.lines_matched) || 0;
    const newest = matched > lines.length ? " The newest " + pluralWord(lines.length, " line") + " of " + grouped(matched) + " are shown." : "";
    const caveat = hubStr(report.caveat) ? " " + visible(report.caveat) : "";
    words.textContent = pluralWord(priced.length, " price") + " in " + pluralWord(kept, " Trade-channel line") +
      " wowlab keeps, newest first." + newest + caveat + (kept ? "" : " The crew book keeps Trade lines only while its Trade switch is on in the game (/wowlab crew trade on).");
    const side = { sell: "asked", buy: "offered" };
    list.replaceChildren(...lines.map((l, n) => {
      const parts = rows.filter((r) => r.line === n).map((r) => {
        const how = Object.prototype.hasOwnProperty.call(side, l.side) ? side[l.side] : "asked";
        const id = hubNum(r.item_id);
        const price = crewMoney(r.copper);
        return visible(r.item_name) + " (item " + (id === null ? "?" : id) + "): " + (price ? price + " " + how : "no price");
      });
      const times = hubNum(l.times);
      const again = times !== null && times > 1 ? " (said " + times + " times)" : "";
      return make("li", parts.join("; ") + ". " + visible(hubStr(l.who) || "") + ", " + crewWhen(l.last_at) + again + ": " + visible(l.text));
    }));
    byId("crew-prices-title").focus();
  }
  byId("crew-prices-show").addEventListener("click", () => showCrewPrices());
  byId("crew-prices-item").addEventListener("change", () => showCrewPrices());

  byId("crew-matches-show").addEventListener("click", () => showCrewMatches(true, false));
  byId("crew-world-show").addEventListener("click", () => showCrewMatches(true, true));

  // `crew scan-log` (M20-18; M20-19: every log not read before, oldest
  // first): read into wowlab's own crew database (nothing in the game folder
  // changes), then the list again. Each part of a read is kept as it is
  // read, so a run stopped at the time limit keeps what it read and the next
  // press reads on from there.
  async function scanCrewLog() {
    const seq = ++crew.scanSeq;
    const button = byId("crew-scan-log");
    button.disabled = true;
    crewSay("Reading every combat log not read before… Many logs can take a while.", false);
    const reply = await runJson(["crew", "scan-log"], crewParams({}));
    button.disabled = false;
    if (seq !== crew.scanSeq) return;
    const report = reply.data;
    if (reply.timedOut) {
      await loadCrew();
      crewSay("Reading the combat logs took longer than the page waits for. What was read is kept; press the button again to read on.", true);
      return;
    }
    if (!report || typeof report.words !== "string") {
      crewSay(reply.error ? shown(reply.error) : "The combat logs' read came back in a shape this page does not know.", true);
      return;
    }
    await loadCrew();
    // M22-22: the map table's lines (why it was not used, what the re-check
    // of earlier reads removed) follow the read's own sentence.
    const mapLines = Array.isArray(report.map_lines) ? report.map_lines.filter((l) => typeof l === "string") : [];
    crewSay([report.words, ...mapLines].map((l) => visible(l)).join(" "), false);
    drawMapsOffer(report);
  }
  byId("crew-scan-log").addEventListener("click", () => scanCrewLog());

  // M22-22: the open world is told from dungeons, raids and battlegrounds
  // by the game's map table, one download per game version. When a read
  // says it is not downloaded, one button downloads it (`db2 fetch Map`, for
  // the read's flavor) and reads again, which checks what earlier reads
  // kept against it.
  function drawMapsOffer(report) {
    const button = byId("crew-maps-fetch");
    // Only a table not downloaded: one that is downloaded but cannot be read
    // is never replaced by a download, so none is offered for it.
    const missing = report && report.map_table_state === "missing" && hubStr(report.map_version) && hubStr(report.flavor_folder);
    crew.mapsFlavor = missing ? report.flavor_folder : "";
    button.hidden = !missing;
    byId("crew-maps-note").hidden = !missing;
  }

  async function fetchMapTable() {
    const flavor = crew.mapsFlavor;
    if (!flavor) return;
    const button = byId("crew-maps-fetch");
    button.disabled = true;
    crewSay("Downloading the game's map table…", false);
    const reply = await runJson(["db2", "fetch"], { table: "Map", flavor: flavor }, false, true);
    button.disabled = false;
    if (reply.error) {
      crewSay("The map table could not be downloaded: " + shown(reply.error), true);
      return;
    }
    button.hidden = true;
    byId("crew-maps-note").hidden = true;
    crew.mapsFlavor = "";
    await scanCrewLog();
  }
  byId("crew-maps-fetch").addEventListener("click", () => fetchMapTable());
  byId("crew-player-matches-show").addEventListener("click", () => showPlayerMatches());

  function clearCrewConfirm() {
    crew.pending = null;
    byId("crew-confirm-box").hidden = true;
    byId("crew-plan-box").hidden = true;
    byId("crew-plan-lines").textContent = "";
    byId("crew-plan-lines").hidden = true;
    byId("crew-confirm-note").textContent = "";
    const button = byId("crew-confirm");
    button.hidden = true;
    button.disabled = true;
    button.textContent = "Confirm";
    byId("crew-act-said").textContent = "";
    byId("crew-act-said").hidden = true;
  }

  function closeCrewPlayer() {
    crew.key = null;
    crew.outside = null;
    crew.showSeq += 1;
    crew.actSeq += 1;
    clearCrewConfirm();
    crewActSay("", false);
    byId("crew-player").hidden = true;
    byId("crew-player-lines").replaceChildren();
    clearPlayerProfiles("crew");
    clearPlayerMatches();
    clearCrewMessages();
    clearBnet("crew");
  }

  function clearPlayerMatches() {
    byId("crew-player-matches-words").textContent = "";
    byId("crew-player-matches-words").hidden = true;
    byId("crew-player-matches").replaceChildren();
    byId("crew-player-matches").hidden = true;
  }

  // Opens one player: what `crew show` prints, line by line, then the three
  // changes. `key` is the stored key from the list, sent as it is.
  async function openCrewPlayer(key) {
    const seq = ++crew.showSeq;
    crew.actSeq += 1;
    if (key !== crew.outside) crew.outside = null;
    crew.key = key;
    clearCrewConfirm();
    crewActSay("", false);
    byId("crew-player").hidden = false;
    byId("crew-actions").hidden = true;
    byId("crew-note-codes").hidden = true;
    clearPlayerMatches();
    clearCrewMessages();
    clearPlayerProfiles("crew");
    byId("crew-player-title").textContent = visible(key);
    // The armory profile panel (M22-11): remembered, run only on a click.
    bnetFor("crew", key, crew.report && hubStr(crew.report.flavor_folder) ? { flavor: crew.report.flavor_folder } : {});
    const lines = byId("crew-player-lines");
    lines.replaceChildren(make("li", "Reading…"));
    const reply = await runJson(["crew", "show"], crewParams({ name: key }));
    if (seq !== crew.showSeq) return;
    const report = reply.data;
    const said = report && Array.isArray(report.lines) ? report.lines.filter((l) => typeof l === "string") : null;
    if (!said) {
      lines.replaceChildren();
      crewActSay(reply.error ? shown(reply.error) : "This player's entry came back in a shape this page does not know.", true);
      return;
    }
    lines.replaceChildren(...said.map((line) => make("li", visible(line.trim()))));
    const player = report.player && typeof report.player === "object" ? report.player : null;
    if (player) drawPlayerProfiles("crew", player.links);
    if (player) drawCrewMessages(report.messages);
    if (player) {
      byId("crew-rate-value").value = hubStr(player.rating) || "none";
      // The note as it is shown: a control character in it is shown as its
      // code here too, and a plan of an edited note writes what is seen.
      const stored = typeof player.note === "string" ? player.note : "";
      byId("crew-note-text").value = visible(stored);
      // Said before any edit: saving writes the codes as they are shown.
      byId("crew-note-codes").hidden = visible(stored) === stored;
      byId("crew-actions").hidden = false;
    }
    byId("crew-player-title").focus();
  }

  // The plan run of one change; Confirm is offered only when the server
  // minted a token for it, with the server's plan lines, note and label.
  async function crewPlan(command, extra) {
    if (crew.key === null) return;
    const seq = ++crew.actSeq;
    clearCrewConfirm();
    crewActSay("Working out what would change…", false);
    const params = withFlavor(command, crewParams(Object.assign({ name: crew.key }, extra)));
    const reply = await postRun({ command: command, params: params });
    if (seq !== crew.actSeq) return;
    if (reply.error) {
      crewActSay(reply.error, true);
      return;
    }
    const result = reply.result;
    const outcome = result.outcome && typeof result.outcome.text === "string" ? result.outcome : null;
    const offer = result.confirm && result.confirm.stage === "plan" ? result.confirm : null;
    const token = offer && typeof offer.token === "string" && offer.token ? offer.token : null;
    if (!token) {
      let nothing = false;
      try {
        const report = JSON.parse(result.stdout);
        nothing = result.exit_code === 0 && Boolean(report) && report.changed === false;
      } catch (_) {
        // no report: the command's own words say why
      }
      crewActSay(nothing ? "Nothing would change: it is already so." : outcome ? outcome.text : "", !nothing);
      const text = String(result.stderr || "").trim();
      const box = byId("crew-act-said");
      box.textContent = shown(text);
      box.hidden = !text;
      return;
    }
    crew.pending = { command: command, params: params, token: token };
    crewActSay(outcome ? outcome.text : "", false);
    const lines = Array.isArray(offer.plan_lines) ? offer.plan_lines.filter((l) => typeof l === "string") : [];
    const planLines = byId("crew-plan-lines");
    planLines.textContent = lines.map(shown).join("\n");
    planLines.hidden = lines.length === 0;
    byId("crew-plan-box").hidden = false;
    byId("crew-confirm-box").hidden = false;
    byId("crew-confirm-note").textContent = typeof offer.note === "string" ? shown(offer.note) : "";
    const button = byId("crew-confirm");
    if (typeof offer.label === "string" && offer.label) button.textContent = offer.label;
    button.hidden = false;
    button.disabled = false;
    byId("crew-plan-heading").focus();
  }

  // The confirmed run of the plan shown: its command and parameters as the
  // plan ran them, and the server's token; one click, one run.
  async function crewConfirm() {
    const plan = crew.pending;
    if (plan === null) return;
    crew.pending = null;
    const seq = ++crew.actSeq;
    const button = byId("crew-confirm");
    button.disabled = true;
    button.hidden = true;
    crewActSay("Writing…", false);
    const reply = await postRun({ command: plan.command, params: plan.params, confirm: plan.token });
    // The store and the install may have changed: the backup line reads again.
    backup.stale = true;
    if (seq !== crew.actSeq) return;
    byId("crew-plan-box").hidden = true;
    if (reply.error) {
      crewActSay(reply.error, true);
      byId("crew-act-status").focus();
      return;
    }
    const result = reply.result;
    const outcome = result.outcome && typeof result.outcome.text === "string" ? result.outcome : null;
    const alert = Boolean(outcome && outcome.alert);
    const status = outcome ? outcome.text : "";
    const note = result.confirm && typeof result.confirm.note === "string" ? result.confirm.note : "";
    const text = result.exit_code !== 0 ? String(result.stderr || "").trim() : "";
    const tell = () => {
      crewActSay(status, alert);
      byId("crew-confirm-note").textContent = shown(note);
      byId("crew-confirm-box").hidden = !note;
      const box = byId("crew-act-said");
      box.textContent = shown(text);
      box.hidden = !text;
    };
    tell();
    byId("crew-act-status").focus();
    const key = crew.key;
    let reached = "";
    try {
      const report = JSON.parse(result.stdout);
      if (report && typeof report.not_reached === "string") reached = report.not_reached;
    } catch (_) {
      // no report: a refusal, said above
    }
    // A player forgotten is gone from the list: the panel goes, opened from Live or not.
    if (plan.command[1] === "forget") crew.outside = null;
    await loadCrew();
    if (crew.key === null && result.exit_code === 0) {
      // Forgotten: the player's panel went with them, so the list's own
      // line says what was done, what a forget does not reach, and the
      // journal record.
      crewSay([status, shown(reached), shown(note)].filter(Boolean).join(" "), alert);
      return;
    }
    if (seq !== crew.actSeq) return;
    if (key !== null && crew.key === key && plan.command[1] !== "forget") {
      // The entry as it is now, with what was just said kept under it.
      await openCrewPlayer(key);
      if (crew.key !== key) return;
      tell();
      byId("crew-act-status").focus();
    }
  }

  // ─── Enemies and Friends (M25-08) ───
  // Two cards and their lists, from the players `crew list` gave (filters
  // apply). One player can be on both sides. Icons: one `art icons` a
  // flavor, a class by its token, a race by its name; else the word.
  const CREW_SIDES = {
    enemies: { title: "Enemies", one: " enemy", many: " enemies" },
    friends: { title: "Friends", one: " friend", many: " friends" },
  };
  crew.side = null; // the open list's side, or null
  crew.icons = new Map(); // a flavor: { class: Map, race: Map }, null while read
  const crewN = (v) => hubNum(v) || 0;
  const crewObj = (v) => (v && typeof v === "object" ? v : null);

  const crewKos = (p) => Boolean(crewObj(p.spy) && p.spy.kos === true);
  const crewSidesOf = (p) => ({
    enemies: crewTimes(p, "enemies") > 0 || p.pvp_side === "against" || crewKos(p) || Boolean(crewObj(p.spy) && p.spy.is_enemy === true),
    friends: crewTimes(p, "friends") > 0 || p.pvp_side === "with",
  });

  // An enemy's fights (Spy's sightings apart); a friend's groups or matches
  // on your side, the larger (a match is usually a group), and world fights.
  function crewTimes(p, side) {
    if (side !== "enemies") return Math.max(crewN(p.met), crewN(p.allied)) + crewN(p.world_allied);
    const r = crewObj(p.record);
    return r && crewN(r.fights) ? crewN(r.fights) : crewN(p.faced) + crewN(p.world_faced);
  }
  const crewSeen = (p) => (crewObj(p.spy) ? crewN(p.spy.sightings) : 0);

  const crewNemesis = (p) => crewObj(crewObj(p.record) && p.record.personal) && p.record.personal.nemesis === true;
  const crewRival = (p) => crewObj(crewObj(p.record) && p.record.team) && p.record.team.rival === true;

  function crewMarks(p) {
    const marks = [];
    const add = (text) => marks[marks.push(make("span", text)) - 1];
    if (crewNemesis(p)) add("Nemesis").className = "badge badge-nemesis";
    if (crewRival(p)) add("Rival team").className = "badge badge-rival";
    if (crewKos(p)) add("Kill on sight").className = "badge badge-kos";
    if (p.rating === "good") add("Rated good").className = "badge badge-good";
    if (p.rating === "bad") add("Rated bad").className = "badge badge-bad";
    return marks;
  }

  // "4 fights, 1-3": your killing blows on them, then theirs on you.
  function crewScore(p, side) {
    const r = crewObj(p.record);
    const me = r && crewObj(r.personal) ? r.personal : {};
    const fights = r ? crewN(r.fights) : 0;
    const record = fights ? pluralWord(fights, " fight") + ", " + crewN(me.kills) + "-" + crewN(me.deaths) : "";
    if (side === "enemies") return record || "no fight kept";
    const parts = [];
    const met = crewN(p.met);
    const allied = crewN(p.allied);
    const matches = (allied === 1 ? "1 match" : allied + " matches") + " on your side";
    // Matches on your side within the groups, or said apart.
    if (met) parts.push(pluralWord(met, " group") + (allied && allied <= met ? " (" + (allied === 1 ? "1 a match on your side" : matches) + ")" : ""));
    if (allied > met) parts.push(matches);
    if (crewN(p.world_allied)) parts.push(pluralWord(crewN(p.world_allied), " fight") + " beside you");
    if (record) parts.push(record + " against you");
    return parts.join(" · ") || "no group kept";
  }

  function crewLastSeen(p) {
    const spy = crewObj(p.spy) || {};
    const spyWhere = [spy.zone, spy.sub_zone].filter(hubStr).join(", ");
    const seen = [
      [p.last, p.where, "grouped"], [p.pvp_last, p.pvp_map, "in a match"],
      [p.world_last, p.world_zone, "fought"], [spy.last_seen, spyWhere, "seen by Spy"],
    ].filter(([t]) => hubNum(t) !== null).sort((a, b) => b[0] - a[0]);
    if (!seen.length) return "never seen";
    const [t, where, how] = seen[0];
    const said = "last " + how + " " + (crewDay(t) || NOT_RECORDED);
    if (!hubStr(where)) return said;
    // Spy keeps where you stood.
    return said + (how === "seen by Spy" ? ", you were in " : " in ") + visible(where);
  }

  function crewArtFor(kind, value) {
    const flavor = crew.report ? hubStr(crew.report.flavor_folder) : null;
    const icons = flavor ? crew.icons.get(flavor) : null;
    const found = icons && hubStr(value) ? icons[kind].get(value) : null;
    return found && artAddress(found) ? found : null;
  }

  function crewIcon(kind, value, word) {
    if (!word) return null;
    const found = crewArtFor(kind, value);
    const box = make("span", found ? "" : word);
    if (!found) {
      box.className = "crew-glyph";
      return box;
    }
    box.className = "art-icon crew-icon";
    box.appendChild(make("span", word)).className = "unseen";
    artInto(box, found);
    return box;
  }

  function crewWho(p) {
    const spy = crewObj(p.spy) || {};
    const pick = (k) => hubStr(p[k]) || hubStr(spy[k]);
    const token = pick("class_token");
    return { token: token, klass: crewClass(token), race: pick("race"), guild: pick("guild"),
      level: hubNum(p.level) !== null ? p.level : hubNum(spy.level) };
  }

  function crewOpen(key) {
    const open = make("button", visible(key));
    open.type = "button";
    open.className = "hub-open";
    open.addEventListener("click", () => openCrewPlayer(key));
    return open;
  }

  const CREW_ROW_ACTS = [["Rate good", "good"], ["Rate bad", "bad"], ["Note", "note"], ["Forget", "forget"], ["Look up", "look"]];

  function crewSideRow(p, side) {
    const who = crewWho(p);
    const li = make("li");
    li.className = "crew-row";
    const pics = make("span");
    pics.className = "crew-pics";
    const portrait = typeof p.portrait === "string" ? picture(p.portrait, "portrait") : null;
    pics.append(...[portrait, crewIcon("class", who.token, who.klass),
      crewIcon("race", who.race, who.race ? visible(who.race) : null)].filter(Boolean));
    const body = make("div");
    body.className = "crew-row-body";
    const head = body.appendChild(make("div"));
    head.className = "crew-row-head";
    head.append(crewOpen(p.key), ...crewMarks(p));
    const facts = [who.level === null ? "" : "level " + who.level, who.guild ? visible(who.guild) : ""].filter(Boolean);
    body.appendChild(make("p", [facts.join(", "), crewScore(p, side), crewLastSeen(p)].filter(Boolean).join(" · "))).className = "crew-row-facts";
    const acts = make("div");
    acts.className = "crew-row-acts";
    for (const [text, act] of CREW_ROW_ACTS) {
      const button = make("button", text);
      button.type = "button";
      button.appendChild(make("span", " " + visible(p.key))).className = "unseen";
      button.addEventListener("click", () => crewRowAct(p.key, act));
      acts.appendChild(button);
    }
    li.append(pics, body, acts);
    return li;
  }

  // Opens the player's panel, then plans (rate, forget) or moves the focus.
  async function crewRowAct(key, act) {
    await openCrewPlayer(key);
    if (crew.key !== key || byId("crew-actions").hidden) return;
    if (act === "good" || act === "bad") {
      byId("crew-rate-value").value = act;
      await crewPlan(["crew", "rate"], { rating: act });
    } else if (act === "forget") await crewPlan(["crew", "forget"], {});
    else if (act === "note") byId("crew-note-text").focus();
    else (["armory", "raiderio", "journey"].map((s) => byId("crew-profile-" + s)).find((a) => !a.hidden) || byId("crew-player-title")).focus();
  }

  function crewTop(players, side) {
    const seen = (p) => (side === "enemies" ? crewSeen(p) : 0);
    const ranked = players.map((p) => [p, crewTimes(p, side)])
      .sort((a, b) => b[1] - a[1] || seen(b[0]) - seen(a[0])).slice(0, 5);
    return ranked.map(([p, times]) => {
      const said = side === "enemies"
        ? [times ? "fought " + pluralWord(times, " time") : "", seen(p) ? "seen " + pluralWord(seen(p), " time") + " by Spy" : ""]
        : ["with you " + pluralWord(times, " time")];
      // No fight, no sighting: say why they are an enemy.
      const why = crewKos(p) ? "on Spy's kill-on-sight list" : p.pvp_side === "against" ? "against you in the latest match" : "an enemy to Spy";
      const li = make("li");
      li.append(crewOpen(p.key), " " + (said.filter(Boolean).join(", ") || why));
      return li;
    });
  }

  function drawCrewSides() {
    const report = crew.report;
    const on = Boolean(report) && report.state !== "not_turned_on";
    const players = on && Array.isArray(report.players) ? report.players.filter((p) => p && typeof p.key === "string") : [];
    const sides = {};
    byId("crew-home").hidden = !on || crew.side !== null;
    const narrowed = (on && Object.keys(crewFilters()).some((k) => k !== "sort") ? ", as filtered above" : "") +
      (on && hubNum(report.matched) > players.length ? ", on this page" : "");
    // Those seen once are left out of both sides; said once, under the cards
    // or the list, for the whole book.
    const once = on ? hubNum(report.below_min_met) || 0 : 0;
    const onceNote = byId("crew-once-note");
    onceNote.textContent = once === 1 ? "1 person seen once is not counted." : grouped(once) + " people seen once are not counted.";
    onceNote.hidden = once === 0;
    for (const side of Object.keys(CREW_SIDES)) {
      const list = (sides[side] = players.filter((p) => crewSidesOf(p)[side]));
      const words = CREW_SIDES[side];
      byId("crew-" + side + "-count").textContent = (list.length === 1 ? "1" + words.one : grouped(list.length) + words.many) + narrowed;
      const named = (test) => list.filter(test).map((p) => visible(p.key)).join(", ");
      byId("crew-" + side + "-marks").textContent = [["Nemesis: ", named(crewNemesis)], ["Rivals: ", named(crewRival)]]
        .filter(([, n]) => n).map(([w, n]) => w + n + ".").join(" ");
      byId("crew-" + side + "-top").replaceChildren(...crewTop(list, side));
      byId("crew-" + side + "-open").disabled = list.length === 0;
    }
    const box = byId("crew-side");
    box.hidden = !on || crew.side === null;
    if (box.hidden) return;
    const list = sides[crew.side];
    byId("crew-side-title").textContent = CREW_SIDES[crew.side].title + " (" + grouped(list.length) + narrowed + ")";
    byId("crew-side-rows").replaceChildren(...list.map((p) => crewSideRow(p, crew.side)));
  }

  function openCrewSide(side) {
    crew.side = side;
    drawCrewSides();
    byId(side ? "crew-side-title" : "crew-enemies-open").focus();
  }

  for (const side of Object.keys(CREW_SIDES)) {
    const open = byId("crew-" + side + "-open");
    open.addEventListener("click", () => openCrewSide(side));
    byId("crew-" + side).addEventListener("click", (e) => {
      if (!open.disabled && !(e.target && e.target.closest && e.target.closest("button"))) openCrewSide(side);
    });
  }
  byId("crew-side-back").addEventListener("click", () => openCrewSide(null));

  // A failed read is tried again with the next list read.
  async function crewArt() {
    const flavor = crew.report ? hubStr(crew.report.flavor_folder) : null;
    if (!flavor || crew.icons.has(flavor) || !offered({ command: ["art", "icons"], params: { flavor: flavor } })) return;
    crew.icons.set(flavor, null);
    const asked = crew.icons;
    const data = (await runJson(["art", "icons"], { flavor: flavor }, true, true)).data;
    // Cleared while it ran: read again.
    if (crew.icons !== asked) {
      if (crew.icons.size === 0) crewArt();
      return;
    }
    if (!data || !Array.isArray(data.classes) || !Array.isArray(data.races)) {
      crew.icons.delete(flavor);
      return;
    }
    const icon = (i) => crewObj(i.image) && Object.assign({ state: "ready" }, i.image);
    const got = { class: new Map(), race: new Map() };
    for (const i of objects(data.classes)) if (hubStr(i.key) && icon(i)) got.class.set(i.key, icon(i));
    // Male first, female where the male is missing.
    for (const sex of ["male", "female"]) {
      for (const i of objects(data.races)) {
        if (i.sex === sex && hubStr(i.name) && icon(i) && !got.race.has(i.name)) got.race.set(i.name, icon(i));
      }
    }
    crew.icons.set(flavor, got);
    drawCrewSides();
  }

  // ─── the record on the in-game tooltip (M22-04) ───
  // `crew send`: its plan run, then Confirm with the server's token,
  // exactly as a change to one player goes (crewPlan, crewConfirm). The
  // records are what the command adds up; the page only shows its words.
  const SEND = ["crew", "send"];

  function crewSendSay(text, isError) {
    const node = byId("crew-send-status");
    announce(node, text, Boolean(isError));
    node.classList.toggle("error", Boolean(isError));
  }

  function clearCrewSend() {
    crew.sendPending = null;
    byId("crew-send-box").hidden = true;
    byId("crew-send-lines").textContent = "";
    byId("crew-send-lines").hidden = true;
    byId("crew-send-note").textContent = "";
    const button = byId("crew-send-confirm");
    button.hidden = true;
    button.disabled = true;
    button.textContent = "Confirm";
    byId("crew-send-said").textContent = "";
    byId("crew-send-said").hidden = true;
  }

  function crewSendSaid(text) {
    const box = byId("crew-send-said");
    box.textContent = shown(text);
    box.hidden = !text;
  }

  // Only for a book the list read: the plan names its account and flavor.
  async function crewSendPlan() {
    if (!crew.report || crew.report.state === "not_turned_on") return;
    const seq = ++crew.sendSeq;
    clearCrewSend();
    crewSendSay("Adding up the records…", false);
    const params = withFlavor(SEND, crewParams({}));
    const reply = await postRun({ command: SEND, params: params });
    if (seq !== crew.sendSeq) return;
    if (reply.error) {
      crewSendSay(reply.error, true);
      return;
    }
    const result = reply.result;
    const outcome = result.outcome && typeof result.outcome.text === "string" ? result.outcome : null;
    const offer = result.confirm && result.confirm.stage === "plan" ? result.confirm : null;
    const token = offer && typeof offer.token === "string" && offer.token ? offer.token : null;
    if (!token) {
      let nothing = false;
      try {
        const report = JSON.parse(result.stdout);
        nothing = result.exit_code === 0 && Boolean(report) && report.changed === false;
      } catch (_) {
        // no report: the command's own words say why
      }
      crewSendSay(nothing ? "Nothing to send: the game already holds these records." : outcome ? outcome.text : "", !nothing);
      crewSendSaid(String(result.stderr || "").trim());
      return;
    }
    crew.sendPending = { params: params, token: token };
    crewSendSay(outcome ? outcome.text : "", false);
    const lines = Array.isArray(offer.plan_lines) ? offer.plan_lines.filter((l) => typeof l === "string") : [];
    const planLines = byId("crew-send-lines");
    planLines.textContent = lines.map(shown).join("\n");
    planLines.hidden = lines.length === 0;
    byId("crew-send-box").hidden = false;
    byId("crew-send-note").textContent = typeof offer.note === "string" ? shown(offer.note) : "";
    const button = byId("crew-send-confirm");
    if (typeof offer.label === "string" && offer.label) button.textContent = offer.label;
    button.hidden = false;
    button.disabled = false;
    byId("crew-send-heading").focus();
  }

  // The confirmed run of the plan shown: its parameters as the plan ran
  // them, and the server's token; one click, one run.
  async function crewSendConfirm() {
    const plan = crew.sendPending;
    if (plan === null) return;
    crew.sendPending = null;
    const seq = ++crew.sendSeq;
    const button = byId("crew-send-confirm");
    button.disabled = true;
    button.hidden = true;
    crewSendSay("Writing…", false);
    const reply = await postRun({ command: SEND, params: plan.params, confirm: plan.token });
    // The store and the install may have changed: the backup line reads again.
    backup.stale = true;
    if (seq !== crew.sendSeq) return;
    byId("crew-send-box").hidden = true;
    if (reply.error) {
      crewSendSay(reply.error, true);
      return;
    }
    const result = reply.result;
    const outcome = result.outcome && typeof result.outcome.text === "string" ? result.outcome : null;
    const note = result.confirm && typeof result.confirm.note === "string" ? result.confirm.note : "";
    crewSendSay([outcome ? outcome.text : "", shown(note)].filter(Boolean).join(" "), Boolean(outcome && outcome.alert));
    crewSendSaid(result.exit_code !== 0 ? String(result.stderr || "").trim() : "");
  }

  byId("crew-send-plan").addEventListener("click", () => crewSendPlan());
  byId("crew-send-confirm").addEventListener("click", () => crewSendConfirm());

  byId("crew-rate").addEventListener("click", () => crewPlan(["crew", "rate"], { rating: byId("crew-rate-value").value || "none" }));
  byId("crew-note").addEventListener("click", () => crewPlan(["crew", "note"], { text: byId("crew-note-text").value }));
  byId("crew-forget").addEventListener("click", () => crewPlan(["crew", "forget"], {}));
  byId("crew-confirm").addEventListener("click", () => crewConfirm());

  // ─── a held sync (M22-07) ───
  // `crew list` syncs the crew book into wowlab's crew database by itself,
  // except a book that is held: one wowlab put back (a restore, an undo or
  // a merge) or one the database was not filled from. Its report says so
  // (`sync.state` "held", with its words); this panel offers `crew sync`'s
  // plan run, then Confirm with the server's token, as the crew book's
  // other changes go, and reads the list again after. The plan and its
  // words are the command's; the page only shows them.
  const SYNC = ["crew", "sync"];
  const crewHeld = { seq: 0, pending: null };

  function crewHeldSay(text, isError) {
    const node = byId("crew-held-status");
    announce(node, text, Boolean(isError));
    node.classList.toggle("error", Boolean(isError));
  }

  function crewHeldSaid(text) {
    const box = byId("crew-held-said");
    box.textContent = shown(text);
    box.hidden = !text;
  }

  function clearCrewHeld() {
    crewHeld.pending = null;
    byId("crew-held-box").hidden = true;
    byId("crew-held-lines").textContent = "";
    byId("crew-held-lines").hidden = true;
    byId("crew-held-note").textContent = "";
    const button = byId("crew-held-confirm");
    button.hidden = true;
    button.disabled = true;
    button.textContent = "Confirm";
    crewHeldSaid("");
  }

  // The panel, from a list report's `sync`: shown only while it is held.
  function drawCrewHeld(sync) {
    const held = Boolean(sync) && typeof sync === "object" && sync.state === "held";
    const panel = byId("crew-held");
    if (!held) {
      if (!panel.hidden) {
        ++crewHeld.seq;
        clearCrewHeld();
      }
      panel.hidden = true;
      return;
    }
    byId("crew-held-words").textContent = visible(hubStr(sync.words) || "");
    panel.hidden = false;
  }

  async function crewHeldPlan() {
    const seq = ++crewHeld.seq;
    clearCrewHeld();
    crewHeldSay("Working out what a sync would change…", false);
    const params = withFlavor(SYNC, crewParams({}));
    const reply = await postRun({ command: SYNC, params: params });
    if (seq !== crewHeld.seq) return;
    if (reply.error) {
      crewHeldSay(reply.error, true);
      return;
    }
    const result = reply.result;
    const outcome = result.outcome && typeof result.outcome.text === "string" ? result.outcome : null;
    const offer = result.confirm && result.confirm.stage === "plan" ? result.confirm : null;
    const token = offer && typeof offer.token === "string" && offer.token ? offer.token : null;
    if (!token) {
      // Not held any more (it synced as a list's sync does), or refused:
      // the command's own words, then the list as it is now.
      crewHeldSay(outcome ? outcome.text : "", Boolean(outcome && outcome.alert));
      crewHeldSaid(String(result.stderr || "").trim());
      await loadCrew();
      return;
    }
    crewHeld.pending = { params: params, token: token };
    crewHeldSay(outcome ? outcome.text : "", false);
    const lines = Array.isArray(offer.plan_lines) ? offer.plan_lines.filter((l) => typeof l === "string") : [];
    const planLines = byId("crew-held-lines");
    planLines.textContent = lines.map(shown).join("\n");
    planLines.hidden = lines.length === 0;
    byId("crew-held-box").hidden = false;
    byId("crew-held-note").textContent = typeof offer.note === "string" ? shown(offer.note) : "";
    const button = byId("crew-held-confirm");
    if (typeof offer.label === "string" && offer.label) button.textContent = offer.label;
    button.hidden = false;
    button.disabled = false;
    byId("crew-held-heading").focus();
  }

  // The confirmed run of the plan shown: its parameters as the plan ran
  // them, and the server's token; one click, one run; then the list again,
  // which hides the panel once the sync went through.
  async function crewHeldConfirm() {
    const plan = crewHeld.pending;
    if (plan === null) return;
    crewHeld.pending = null;
    const seq = ++crewHeld.seq;
    const button = byId("crew-held-confirm");
    button.disabled = true;
    button.hidden = true;
    crewHeldSay("Syncing…", false);
    const reply = await postRun({ command: SYNC, params: plan.params, confirm: plan.token });
    if (seq !== crewHeld.seq) return;
    byId("crew-held-box").hidden = true;
    if (reply.error) {
      crewHeldSay(reply.error, true);
      return;
    }
    const result = reply.result;
    const outcome = result.outcome && typeof result.outcome.text === "string" ? result.outcome : null;
    const note = result.confirm && typeof result.confirm.note === "string" ? result.confirm.note : "";
    const said = [outcome ? outcome.text : "", shown(note)].filter(Boolean).join(" ");
    if (result.exit_code !== 0) {
      crewHeldSay(said, true);
      crewHeldSaid(String(result.stderr || "").trim());
      return;
    }
    let words = "";
    try {
      const report = JSON.parse(result.stdout);
      if (report && typeof report.words === "string") words = visible(report.words);
    } catch (_) {
      // no report: the run's own outcome says how it ended
    }
    crewHeldSay("", false);
    await loadCrew();
    // The panel is hidden now: the sync's words go on the tab's status line.
    crewSay(words || said, false);
  }

  byId("crew-held-plan").addEventListener("click", () => crewHeldPlan());
  byId("crew-held-confirm").addEventListener("click", () => crewHeldConfirm());


  // ─── look up (M22-08) ───
  // What `lookup --json` finds in the game version's QuestieDB addon and the
  // game's item and zone tables: each hit's heading and lines are the
  // command's own text, shown through `visible()` only, never in an
  // attribute, a class or an id, and no link or address is built from them.
  // Typing searches after a pause; the button searches now. The download
  // offer runs the same command with `fetch`, which fetches only the tables
  // not here yet.

  const LOOKUP_KINDS = [
    ["", "Everything"],
    ["item", "Items"],
    ["npc", "NPCs"],
    ["quest", "Quests"],
    ["object", "Objects"],
  ];
  const lookupState = { seq: 0, timer: null, fetching: false, running: false, queued: null, waiters: [] };
  fillSelect(byId("lookup-kind"), LOOKUP_KINDS);

  function lookupSay(text, isError) {
    const node = byId("lookup-status");
    announce(node, text, Boolean(isError));
    node.classList.toggle("error", Boolean(isError));
  }

  function lookupParams(fetch) {
    const params = { query: byId("lookup-query").value.trim(), limit: "10" };
    if (byId("lookup-kind").value) params.kind = byId("lookup-kind").value;
    if (fetch) params.fetch = true;
    return params;
  }

  function lookupHit(hit) {
    const box = make("section");
    box.className = "panel lookup-hit";
    box.appendChild(make("h3", visible(typeof hit.heading === "string" ? hit.heading : "")));
    const list = make("ul");
    list.className = "crew-lines";
    for (const line of Array.isArray(hit.lines) ? hit.lines : []) {
      if (typeof line === "string") list.appendChild(make("li", visible(line)));
    }
    box.appendChild(list);
    return box;
  }

  function drawLookup(report) {
    const hits = Array.isArray(report.hits) ? report.hits.filter((h) => h && typeof h === "object") : [];
    byId("lookup-hits").replaceChildren(...hits.map(lookupHit));
    const tables = Array.isArray(report.game_tables) ? report.game_tables : [];
    const missing = tables.some((t) => t && t.state === "missing");
    byId("lookup-offer").hidden = !missing;
    byId("lookup-fetch").disabled = lookupState.fetching;
    // The caveat and the notes are the command's own sentences, the ones
    // its text output prints (one fact, one place).
    const caveat = typeof report.caveat === "string" ? report.caveat : "";
    byId("lookup-caveat").textContent = visible(caveat);
    byId("lookup-caveat").hidden = !caveat;
    const notes = Array.isArray(report.notes) ? report.notes.filter((n) => typeof n === "string") : [];
    byId("lookup-left-out").replaceChildren(...notes.map((n) => make("li", visible(n))));
    byId("lookup-left-out").hidden = notes.length === 0;
  }

  // One run at a time: a search asked for while one runs waits, and only the
  // latest of those runs when it ends, so typing never stacks up runs.
  async function runLookup(fetch) {
    const query = byId("lookup-query").value.trim();
    if (!query && !fetch) {
      lookupState.seq += 1;
      lookupState.queued = null;
      byId("lookup-hits").replaceChildren();
      lookupSay("", false);
      return;
    }
    if (lookupState.running) {
      lookupState.queued = { fetch: Boolean(fetch) || Boolean(lookupState.queued && lookupState.queued.fetch) };
      // Settled once the queued run has run, so a caller (the download
      // button) waits for it.
      return new Promise((resolve) => lookupState.waiters.push(resolve));
    }
    lookupState.running = true;
    const seq = ++lookupState.seq;
    try {
      lookupSay(fetch ? "Downloading zone and item names…" : "Looking up…", false);
      const reply = await runJson(["lookup"], lookupParams(fetch), true);
      if (seq !== lookupState.seq) return;
      const report = reply.data;
      if (!report || typeof report !== "object" || typeof report.words !== "string") {
        byId("lookup-hits").replaceChildren();
        byId("lookup-caveat").hidden = true;
        lookupSay(reply.error ? shown(reply.error) : "The lookup came back in a shape this page does not know.", true);
        return;
      }
      drawLookup(report);
      lookupSay(visible(report.words), Boolean(reply.error));
    } finally {
      lookupState.running = false;
      const next = lookupState.queued;
      const waiters = lookupState.waiters;
      lookupState.queued = null;
      lookupState.waiters = [];
      if (next) await runLookup(next.fetch);
      for (const resolve of waiters) resolve();
    }
  }

  function lookupSoon() {
    if (lookupState.timer !== null) clearTimeout(lookupState.timer);
    lookupState.timer = setTimeout(() => {
      lookupState.timer = null;
      runLookup(false);
    }, 400);
  }

  async function fetchLookupTables() {
    if (lookupState.fetching) return;
    lookupState.fetching = true;
    byId("lookup-fetch").disabled = true;
    try {
      await runLookup(true);
    } finally {
      lookupState.fetching = false;
      byId("lookup-fetch").disabled = false;
    }
  }

  byId("lookup-query").addEventListener("input", () => lookupSoon());
  byId("lookup-kind").addEventListener("change", () => runLookup(false));
  byId("lookup-go").addEventListener("click", () => {
    if (lookupState.timer !== null) clearTimeout(lookupState.timer);
    lookupState.timer = null;
    runLookup(false);
  });
  byId("lookup-fetch").addEventListener("click", () => fetchLookupTables());

  // ─── the Characters home (M18-04, docs/design/COMPANION.md) ───
  // Above the table of every character: two status cards, then one card per
  // character folder, then a dashed card that says how a character appears.
  // The backup card is the backup line of the game the header shows, from
  // the hub's report (`backups`); its buttons are the Backups section's own
  // (`backUp`, `restoreBackup`). The addons card counts what the patch-day
  // reads found for that game. A character card holds what the report's row
  // holds, in words (names, never ids, unless the name tables are not
  // downloaded: then the line at the top offers `names fetch`, run as every
  // other leaf is, and the id stands in meanwhile), and, once `char history`
  // has been read for it, its gain. No card shows a folder, a path or an id
  // of wowlab's own; the game is named as people say it (`gameName`). Every
  // value goes in through textContent.

  const homeView = {
    report: null, // the hub's report the cards were drawn from
    gains: new Map(), // a row's key: the gain's words, or "" when it has none
    slots: new Map(), // a row's key: the element its gain goes in
    gainSeq: 0, // the latest gains read; an earlier one still running stops
    fetching: false, // a names download in progress
    state: null, // `state plan`'s reply: {report} or {error}; null before it is read
  };
  // What a backup holds, in the player's words.
  const HOME_HOLDS = "settings, keybinds, macros and addon data";
  const WEEK_MS = 7 * 86400 * 1000;
  // At most this many `char history` runs per read: the most recently
  // played characters, and only those played in the last seven days.
  const GAIN_RUNS = 12;
  // The home card's words when Backups' own sentence holds a path or an id.
  const HOME_BACKUP_FAILED = "The backup could not be taken. See Backups for details.";
  const HOME_RESTORE_UNOFFERED = "Restoring is not offered on this page. See Backups for details.";
  const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  // The class colours COMPANION.md names, by the client's class token: the
  // style sheet has one rule set per token. Any other token is drawn plain.
  const CLASS_TOKENS = [
    "WARRIOR", "PALADIN", "HUNTER", "ROGUE", "PRIEST", "DEATHKNIGHT", "SHAMAN", "MAGE", "WARLOCK", "MONK",
    "DRUID", "DEMONHUNTER", "EVOKER",
  ];
  // A class token's English name when no name table is cached and the
  // token is not one capitalised word.
  const TWO_WORD_CLASSES = { DEATHKNIGHT: "Death Knight", DEMONHUNTER: "Demon Hunter" };
  const HOME_ADDON = "lab"; // `addon install`'s one addon, the lab-addon

  function cardsSay(text, isError) {
    const node = byId("cards-status");
    announce(node, text, Boolean(isError));
    node.classList.toggle("error", Boolean(isError));
  }

  function namesSay(text, isError) {
    const node = byId("names-status");
    announce(node, text, Boolean(isError));
    node.classList.toggle("error", Boolean(isError));
  }

  const rowKey = (row) => [hubStr(row.flavor) || "", row.account, row.realm_folder, row.label].join("\u0000");

  function takeHome(report) {
    homeView.report = report;
    homeView.gains = new Map();
    homeView.gainSeq += 1;
    cardsSay("", false);
    drawNamesOffer();
    drawCards();
    drawHomeStatus();
    artPaint();
    artLoadAll();
  }

  // ─── the names line ───

  function namesMissing() {
    const report = homeView.report;
    return report && Array.isArray(report.names_missing)
      ? objects(report.names_missing).filter((n) => hubStr(n.flavor))
      : [];
  }

  function drawNamesOffer() {
    const missing = namesMissing();
    byId("names-offer").hidden = missing.length === 0 && !byId("names-status").textContent;
    byId("names-fetch").hidden = missing.length === 0;
    byId("names-fetch").disabled = homeView.fetching;
  }

  // Runs `names fetch` for each game version the report says lacks names,
  // one after the other, then reads the report again.
  async function fetchNames() {
    if (homeView.fetching) return;
    const missing = namesMissing();
    if (!missing.length) return;
    homeView.fetching = true;
    drawNamesOffer();
    namesSay("Downloading names…", false);
    let failed = "";
    try {
      for (const flavor of [...new Set(missing.map((n) => n.flavor))]) {
        const reply = await runJson(["names", "fetch"], { flavor: flavor }, true, true);
        if (reply.error) {
          failed = shown(reply.error);
          break;
        }
      }
    } finally {
      homeView.fetching = false;
    }
    if (failed) {
      namesSay("The names could not all be downloaded: " + failed, true);
      drawNamesOffer();
      return;
    }
    crew.icons = new Map();
    namesSay("Names downloaded.", false);
    hub.asked = null;
    loadHub();
  }

  byId("names-fetch").addEventListener("click", () => fetchNames());

  // ─── the status cards ───

  // The game the header shows: the picked one, else the only one.
  function homeFolder() {
    if (runFlavor.picked) return runFlavor.picked;
    return game.folders.length === 1 ? game.folders[0] : "";
  }

  function homeOf(list, folder) {
    return list.find((x) => x.flavor === folder) || list[0] || null;
  }

  function statusLook(card, look) {
    for (const name of ["status-wait", "status-ok", "status-warn"]) card.classList.toggle(name, name === look);
  }

  function drawHomeStatus() {
    drawHomeBackup();
    drawHomeAddons();
    drawHomeState();
  }

  function drawHomeBackup() {
    const card = byId("home-backup");
    const title = byId("home-backup-title");
    const detail = byId("home-backup-detail");
    const now = byId("home-backup-now");
    const restore = byId("home-restore");
    if (!homeView.report) return;
    const line = homeOf(backup.lines, homeFolder());
    now.disabled = backup.busy || line === null;
    restore.disabled = backup.busy;
    restore.hidden = true;
    if (backup.error) {
      statusLook(card, "status-warn");
      title.textContent = "wowlab could not read its backups";
      detail.textContent = "Backups says why.";
      now.disabled = true;
      return;
    }
    if (line === null) {
      statusLook(card, "status-wait");
      title.textContent = "No game to back up";
      detail.textContent = "wowlab found no game version in your game folder.";
      return;
    }
    if (!hubStr(line.snapshot_id)) {
      statusLook(card, "status-warn");
      title.textContent = "Your UI is not backed up yet";
      detail.textContent = "A backup keeps your " + HOME_HOLDS + ".";
      return;
    }
    restore.hidden = false;
    const age = backupAgeWords(line.created_at) || "at a time wowlab cannot read";
    if (line.game_updated === true) {
      statusLook(card, "status-warn");
      title.textContent = "The game updated since your last backup";
      detail.textContent = "Last backup " + age + " · back up now to keep your " + HOME_HOLDS + " as they are.";
      return;
    }
    statusLook(card, "status-ok");
    title.textContent = "Your UI is backed up";
    detail.textContent = age.charAt(0).toUpperCase() + age.slice(1) + " · " + HOME_HOLDS;
  }

  byId("home-backup-now").addEventListener("click", () => {
    const line = homeOf(backup.lines, homeFolder());
    if (line) backUp(line);
  });
  byId("home-restore").addEventListener("click", () => {
    const line = homeOf(backup.lines, homeFolder());
    if (line && hubStr(line.snapshot_id)) restoreBackup(line);
  });

  // "3 are", "1 is": a count and its verb.
  const are = (n) => grouped(n) + (n === 1 ? " is" : " are");

  function drawHomeAddons() {
    const card = byId("home-addons");
    const title = byId("home-addons-title");
    const detail = byId("home-addons-detail");
    if (!homeView.report) return;
    const read = homeOf(patchDay.flavors, homeFolder());
    if (read === null) {
      statusLook(card, "status-wait");
      title.textContent = "Checking your addons…";
      detail.textContent = "";
      return;
    }
    if (read.addons === null) {
      statusLook(card, "status-warn");
      title.textContent = "wowlab could not check your addons";
      detail.textContent = "Addons says why.";
      return;
    }
    const all = read.addons.length;
    const unread = (read.unread || []).length;
    if (all === 0) {
      statusLook(card, unread ? "status-warn" : "status-ok");
      title.textContent = "No addons are installed";
      detail.textContent = unread ? "Some saved data could not be read. See Addons for what it is." : "Nothing to fix.";
      return;
    }
    if (read.interface === null) {
      statusLook(card, "status-warn");
      title.textContent = "wowlab cannot tell which of your " + pluralWord(all, " addon") + " load on this version";
      detail.textContent = "It cannot work out this game's interface version.";
      return;
    }
    const current = read.addons.filter(patchDayCurrent).length;
    const late = read.addons.filter(patchDayLate).length;
    const needy = read.addons.filter((a) =>
      texts(a.missing_dependencies).length > 0 || texts(a.unloadable_dependencies).length > 0).length;
    const unchecked = read.addons.filter((a) => !patchDayCurrent(a) && !patchDayLate(a)).length;
    title.textContent = current === all
      ? (all === 1 ? "Your one addon loads on this version" : "All " + grouped(all) + " addons load on this version")
      : grouped(current) + " of " + grouped(all) + " addons load on this version";
    const parts = [];
    if (late) parts.push(are(late) + " made for another game version, so the game skips " + (late === 1 ? "it" : "them") + ".");
    if (unchecked) parts.push(grouped(unchecked) + " could not be checked.");
    if (needy) parts.push(grouped(needy) + (needy === 1 ? " needs an addon" : " need an addon") + " that will not load.");
    if (unread) parts.push(pluralWord(unread, " saved data file") + " could not be read.");
    const fix = needy > 0 || unread > 0;
    parts.push(fix ? "See Addons for what to fix." : "Nothing to fix.");
    detail.textContent = parts.join(" ");
    statusLook(card, fix ? "status-warn" : "status-ok");
  }

  byId("home-addons-open").addEventListener("click", () => showTab("addons"));

  // ─── the desired-state card (M25-37) ───
  // One run of `state plan`, which reads every desired-state file in
  // wowlab's data folder (the page never names one) and compares each with
  // the game's files. The card counts what differs and lists the first few
  // settings in words; `wowlab state plan` in a terminal lists them all.
  // A run that exits 1 (a file it could not compare) still prints its
  // report, which the card reads. A character is named by its folder's
  // name, never its realm folder or account; every value goes in through
  // textContent.
  const STATE_SHOWN = 5;
  const STATE_VALUE_MAX = 60;
  // The player's word for an addon. Also a file-map row's id, so this one
  // literal is the one test_ui_explorer.py lets through, as it does
  // ADDON_INSTALL; it is a word on the card, not a row.
  const STATE_ADDON_WORD = "addon";
  const STATE_WORDS = {
    cvars: "CVar",
    account_bindings: "account key",
    character_bindings: "character key",
    addons: STATE_ADDON_WORD,
    account_macros: "account macro",
    character_macros: "macro",
  };
  const STATE_NO_LINE = "no line (the game's default)";
  // A CVar may still be set by the account's or the character's own
  // config-cache.wtf, which the file does not keep.
  const STATE_NO_CVAR_LINE = "no line (set elsewhere or the game's default)";
  const STATE_SAVED = "As the game last saved them, when it last exited; only the settings each file lists are compared.";

  async function takeHomeState() {
    const reply = await runJson(["state", "plan"], {}, true, true);
    const report = reply.data;
    homeView.state = report && typeof report === "object" && Array.isArray(report.files)
      ? { report: report }
      : { error: true };
    drawHomeState();
  }

  function stateValue(value) {
    if (typeof value !== "string") return STATE_NO_LINE;
    const text = visible(value);
    return "“" + (text.length > STATE_VALUE_MAX ? text.slice(0, STATE_VALUE_MAX) + "…" : text) + "”";
  }

  function stateWho(plan) {
    const who = typeof plan.character === "string" ? plan.character : "";
    return visible(who.slice(who.lastIndexOf("/") + 1));
  }

  function stateCut(text) {
    const shown = visible(text);
    return shown.length > STATE_VALUE_MAX ? shown.slice(0, STATE_VALUE_MAX) + "…" : shown;
  }

  function stateLine(plan, item) {
    const word = STATE_WORDS[item.section] || "setting";
    const macro = item.section === "account_macros" || item.section === "character_macros";
    // A macro by its name, or its first line when the name is blank, then its id.
    const label = macro && typeof item.label === "string" && item.label !== ""
      ? "“" + stateCut(item.label) + "” (" + visible(String(item.name)) + ")"
      : visible(String(item.name));
    const what = word + " " + label + (item.in_use === false ? " (not in use)" : "");
    let says;
    if (macro && typeof item.field !== "string") says = what + " is not in the game";
    else if (macro && item.field === "body") says = what + ": its text differs";
    else if (macro) says = what + ": its " + visible(String(item.field)) + " is " + stateValue(item.have) +
      ", the file wants " + stateValue(item.want);
    else if (typeof item.have !== "string") {
      says = what + " has " + (item.section === "cvars" ? STATE_NO_CVAR_LINE : STATE_NO_LINE) +
        ", the file wants " + stateValue(item.want);
    }
    else says = what + " is " + stateValue(item.have) + ", the file wants " + stateValue(item.want);
    return stateWho(plan) + ": " + says;
  }

  function drawHomeState() {
    const card = byId("home-state");
    const title = byId("home-state-title");
    const detail = byId("home-state-detail");
    const list = byId("home-state-list");
    list.replaceChildren();
    const read = homeView.state;
    if (read === null) {
      statusLook(card, "status-wait");
      title.textContent = "Checking your desired state…";
      detail.textContent = "";
      return;
    }
    if (!read.report) {
      statusLook(card, "status-warn");
      title.textContent = "wowlab could not check your desired state";
      detail.textContent = "Run wowlab state plan in a terminal to see why.";
      return;
    }
    const plans = objects(read.report.files);
    if (!plans.length) {
      statusLook(card, "status-wait");
      title.textContent = "No desired state kept yet";
      detail.textContent = "wowlab state import --character <name> keeps a character's key bindings, macros " +
        "and addons, and the CVars this computer's Config.wtf holds for every character of this flavor, as a " +
        "file. This card then shows where the game's files differ from it.";
      return;
    }
    const compared = plans.filter((p) => p.error === null);
    const failed = plans.length - compared.length;
    const unread = compared.filter((p) => objects(p.unread).length > 0).length;
    const unknownSet = compared.filter((p) => p.bindings_in_use === null &&
      objects(p.drift).some((d) => d.section === "account_bindings" || d.section === "character_bindings")).length;
    const items = [];
    for (const plan of compared) for (const item of objects(plan.drift)) items.push([plan, item]);
    const parts = [];
    if (items.length) {
      const people = compared.filter((p) => objects(p.drift).length > 0).map(stateWho);
      title.textContent = pluralWord(items.length, " setting") + (items.length === 1 ? " differs" : " differ") +
        " from your desired state";
      parts.push("For " + people.join(", ") + ".");
    } else if (compared.length) {
      title.textContent = compared.length === 1
        ? "Your settings match your desired state"
        : "Your settings match your desired state for all " + grouped(compared.length) + " characters";
    } else {
      title.textContent = "wowlab could not compare your desired state";
    }
    if (compared.length) parts.push(STATE_SAVED);
    if (failed) parts.push(pluralWord(failed, " desired-state file") + " could not be compared.");
    if (unread) parts.push("Some of the game's settings could not be read, so they were not compared.");
    if (unknownSet) parts.push("wowlab has no lab-addon record saying which key bindings the character uses.");
    if (items.length > STATE_SHOWN || failed || unread) parts.push("wowlab state plan lists everything.");
    detail.textContent = parts.join(" ");
    for (const [plan, item] of items.slice(0, STATE_SHOWN)) list.appendChild(make("li", stateLine(plan, item)));
    statusLook(card, items.length || failed || unread || !compared.length ? "status-warn" : "status-ok");
  }

  // ─── the character cards ───

  // "Nov 12", with the year when it is not this year.
  function playedDay(ns) {
    if (typeof ns !== "number" || !Number.isFinite(ns)) return null;
    const when = new Date(Math.floor(ns / 1e6));
    if (Number.isNaN(when.getTime())) return null;
    const day = MONTHS[when.getMonth()] + " " + when.getDate();
    return when.getFullYear() === new Date().getFullYear() ? day : day + ", " + when.getFullYear();
  }

  // The name players see: the character, then the realm when the folder is
  // named for one (a numbered folder is not a name).
  function cardName(row) {
    const name = visible(row.label);
    return row.shape === "realm_name" ? name + "-" + visible(row.realm_folder) : name;
  }

  // The client's token in words ("DEATHKNIGHT": "Deathknight") when no name
  // is downloaded; the id when not even the token is recorded.
  function cardClass(row) {
    if (hubStr(row.class_name)) return visible(row.class_name);
    if (hubStr(row.class_file)) {
      // The two tokens that are two words in English; every other token is one.
      if (Object.prototype.hasOwnProperty.call(TWO_WORD_CLASSES, row.class_file)) {
        return TWO_WORD_CLASSES[row.class_file];
      }
      const word = row.class_file.toLowerCase();
      return visible(word.charAt(0).toUpperCase() + word.slice(1));
    }
    return hubNum(row.class_id) !== null ? "class " + row.class_id : null;
  }

  function cardRace(row) {
    if (hubStr(row.race_name)) return visible(row.race_name);
    return hubNum(row.race_id) !== null ? "race " + row.race_id : null;
  }

  // "Undead Warlock"; with a race not named yet, "Warlock · race 5".
  function cardWho(row) {
    const klass = cardClass(row);
    const race = cardRace(row);
    if (hubStr(row.race_name)) return klass ? race + " " + klass : race;
    return [klass, race].filter((x) => x !== null).join(" · ") || null;
  }

  function classLook(row) {
    const token = hubStr(row.class_file);
    return token && CLASS_TOKENS.includes(token) ? "cls-" + token.toLowerCase() : "";
  }

  // One profession as a chip (M25-07): its icon (the address `char list
  // --summary` read from the game tables, checked as every picture is), its
  // name and its skill over its cap, "133/150". No bar.
  function cardProfession(p) {
    const chip = make("span");
    chip.className = "card-prof prof-chip";
    chip.appendChild(picture(p.icon, "icon"));
    const name = hubStr(p.name) ? visible(p.name) : hubNum(p.skill_line) !== null ? "Skill line " + p.skill_line : "A profession";
    const word = make("span", name);
    word.className = "prof-name";
    chip.appendChild(word);
    const rank = hubNum(p.rank);
    const max = hubNum(p.max_rank);
    if (rank !== null) {
      const of = make("span", max !== null ? rank + "/" + max : String(rank));
      of.className = "card-prof-rank";
      chip.appendChild(of);
    }
    return chip;
  }

  function cardProfessions(row) {
    const list = objects(row.professions);
    if (!list.length) return null;
    const box = make("div");
    box.className = "card-profs";
    for (const p of list.slice(0, 4)) box.appendChild(cardProfession(p));
    return box;
  }

  function cardTile(row) {
    const tile = make("div");
    tile.className = "card-level";
    const word = make("span", "Level ");
    word.className = "unseen";
    tile.appendChild(word);
    tile.appendChild(make("span", hubNum(row.level) !== null ? String(row.level) : "?"));
    return tile;
  }

  function cardHead(row, open) {
    const head = make("div");
    head.className = "card-head";
    head.appendChild(cardTile(row));
    const who = make("div");
    who.className = "card-who";
    const title = make("h3");
    title.className = "card-name";
    if (open) {
      // The name is the card's one button; it covers the whole card, so a
      // click anywhere on it opens the character.
      const button = make("button", cardName(row));
      button.type = "button";
      button.className = "card-open";
      if (typeof open === "function") button.title = "Open from your backup";
      button.addEventListener("click", () => (typeof open === "function" ? open(row) : openCharacter(row)));
      title.appendChild(button);
    } else {
      title.textContent = cardName(row);
    }
    who.appendChild(title);
    const words = recorded(row) ? cardWho(row) : null;
    if (words) {
      const line = make("p", words);
      line.className = "card-class";
      who.appendChild(line);
    }
    head.appendChild(who);
    const ilvl = recorded(row) ? hubNum(row.item_level) : null;
    if (ilvl !== null) {
      const box = make("div");
      box.className = "card-ilvl";
      const big = make("span", ilvl.toFixed(1));
      big.className = "card-ilvl-value";
      box.appendChild(big);
      const small = make("span", "item level");
      small.className = "card-ilvl-word";
      box.appendChild(small);
      head.appendChild(box);
    }
    return head;
  }

  function cardFoot(row, several) {
    const foot = make("div");
    foot.className = "card-foot";
    const parts = [];
    const day = playedDay(row.mtime_ns);
    if (day) parts.push("Last played " + day);
    if (several && hubStr(row.flavor)) parts.push(visible(gameWords(row.flavor)));
    foot.appendChild(make("span", parts.join(" · ")));
    const gain = make("span", homeView.gains.get(rowKey(row)) || "");
    gain.className = "card-gain";
    homeView.slots.set(rowKey(row), gain);
    foot.appendChild(gain);
    return foot;
  }

  function charCard(row, several) {
    const card = make("div");
    card.className = "char-card";
    const look = recorded(row) ? classLook(row) : "";
    if (look) card.classList.add(look);
    if (!recorded(row)) card.classList.add("card-bare");
    const stripe = make("div");
    stripe.className = "card-stripe";
    card.appendChild(stripe);
    const body = make("div");
    body.className = "card-body";
    body.appendChild(cardHead(row, recorded(row)));
    if (recorded(row)) {
      const profs = cardProfessions(row);
      if (profs) body.appendChild(profs);
      const foot = cardFoot(row, several);
      artTiles(foot, row);
      body.appendChild(foot);
    } else {
      const why = row.state === "no_lab_record"
        ? "No details yet. Log in with this character once with the wowlab addon installed, then log out."
        : "wowlab could not read what the addon saved for this character: " +
          (hubStr(row.error) ? shown(row.error) : "no reason given");
      const note = make("p", why);
      note.className = "card-note";
      body.appendChild(note);
      const held = heldRow(row);
      if (held) body.appendChild(heldButton(held));
    }
    card.appendChild(body);
    return card;
  }

  function missingCard() {
    const card = make("div");
    card.className = "char-card card-missing";
    const title = make("h3", "Missing a character?");
    title.className = "card-name";
    card.appendChild(title);
    card.appendChild(make("p", "Log in with it once and log out. The wowlab addon writes down its level, gear and " +
      "professions as you leave, and it shows up here."));
    const install = make("button", "Install the wowlab addon");
    install.type = "button";
    install.className = "link-button";
    install.title = "Shows what installing would change before anything does";
    install.addEventListener("click", () => installAddon(install));
    card.appendChild(install);
    return card;
  }

  // Latest played first; folders with no record after them.
  function cardOrder(rows) {
    const time = (r) => (recorded(r) && hubNum(r.mtime_ns) !== null ? r.mtime_ns : -Infinity);
    return rows.slice().sort((a, b) => {
      if (recorded(a) !== recorded(b)) return recorded(a) ? -1 : 1;
      return time(b) - time(a);
    });
  }

  function drawCards() {
    const box = byId("char-cards");
    const rows = homeView.report ? objects(homeView.report.rows) : [];
    const several = new Set(rows.map((r) => hubStr(r.flavor)).filter(Boolean)).size > 1;
    homeView.slots = new Map();
    art.cards = [];
    const cards = cardOrder(rows).map((row) => charCard(row, several));
    const kept = keptRows().map((row) => keptCard(row));
    box.replaceChildren(...cards, ...kept, missingCard());
  }

  // ─── characters kept only in a backup (M18-06) ───
  // A character whose lab record is no longer in the game folder (a closed
  // beta's folder deleted, a character folder removed) but which a backup
  // holds: `char list --summary` lists it in `kept_in_backups`. Its card
  // is dimmed and comes after the others; it names the game and the
  // backup's date, never a folder, a path or a snapshot id. Opening it
  // reads the backup with `char kept` and draws the character page from
  // that: no keys, nothing that changes anything, and a line that says
  // where the page comes from. Nothing is restored.

  function keptRows() {
    const report = homeView.report;
    if (!report || !Array.isArray(report.kept_in_backups)) return [];
    return objects(report.kept_in_backups).filter(
      (r) => typeof r.label === "string" && typeof r.account === "string" && typeof r.realm_folder === "string" &&
        hubStr(r.flavor),
    );
  }

  // The backup's date as people say it ("Oct 19"), from its UTC time.
  function keptDay(row) {
    const ms = hubStr(row.created_at) ? Date.parse(row.created_at) : NaN;
    return Number.isFinite(ms) ? playedDay(ms * 1e6) : null;
  }

  // The game and the backup's patch, as the header names a game
  // (`gameName`'s words and patch): "WoW Classic Beta · 1.60.1".
  function keptGame(row) {
    const patch = (hubStr(row.snapshot_version) || "").split(".").slice(0, 3).join(".");
    return visible(patch ? gameWords(row.flavor) + " \u00b7 " + patch : gameWords(row.flavor));
  }

  function keptWords(row) {
    const day = keptDay(row);
    return day ? "kept in your backup from " + day : "kept in your backup";
  }

  function keptCard(row) {
    const card = make("div");
    card.className = "char-card card-kept";
    const look = recorded(row) ? classLook(row) : "";
    if (look) card.classList.add(look);
    const stripe = make("div");
    stripe.className = "card-stripe";
    card.appendChild(stripe);
    const body = make("div");
    body.className = "card-body";
    body.appendChild(cardHead(row, recorded(row) ? openKept : false));
    if (recorded(row)) {
      const profs = cardProfessions(row);
      if (profs) body.appendChild(profs);
    } else {
      const note = make("p", "wowlab could not read what your backup holds for this character.");
      note.className = "card-note";
      body.appendChild(note);
    }
    const foot = make("div");
    foot.className = "card-foot";
    foot.appendChild(make("span", keptGame(row) + " \u00b7 " + keptWords(row)));
    body.appendChild(foot);
    card.appendChild(body);
    return card;
  }

  // ─── a backup's record of a folder with no lab record (M18-11) ───
  // A character folder still in the game folder whose WowLab.lua is gone,
  // or never came, while one of this install's backups holds its record:
  // `char list --summary` lists that record in `records_in_backups`, named
  // as the folder is. Its card says so in one line, which
  // opens the page a kept character opens (`char kept`). Nothing is
  // restored.

  function heldRow(row) {
    if (!hub.report || row.state !== "no_lab_record") return null;
    return hub.report.held.find(
      (r) => recorded(r) && r.flavor === row.flavor && r.account === row.account &&
        r.realm_folder === row.realm_folder && r.label === row.label,
    ) || null;
  }

  function heldButton(held) {
    const day = keptDay(held);
    const words = (day ? "Your backup from " + day : "Your backup") + " has a record of this character";
    const button = make("button", words);
    button.type = "button";
    button.className = "link-button held-button";
    button.title = "Opens what your backup holds for this character; nothing is restored";
    button.addEventListener("click", () => openKept(held));
    return button;
  }

  // Opens the character page on a kept character. The Character tab's
  // list is read first, so its own first pick never draws over this one.
  async function openKept(row) {
    showTab("character");
    const token = ++character.opening;
    await loadCharacters();
    // Another tab, pick or open came while the list was read: it wins.
    if (token !== character.opening || tabShown !== "character") return;
    byId("char-picker").value = "";
    await pickKept(row);
    byId("char-back").focus();
  }

  async function pickKept(row) {
    const seq = ++character.seq;
    clearCharacter();
    const name = cardName(row);
    character.entry = {
      label: row.label, account: row.account, realm_folder: row.realm_folder, flavor: row.flavor, kept: row,
    };
    character.kept = row;
    artPaint();
    const line = byId("char-kept");
    const day = keptDay(row);
    // A folder still in the game folder with no record of its own (M18-11)
    // is not gone: the line says what is.
    const why = row.folder_present === true
      ? ". This character's folder is still in your game folder but holds no lab record; your backup has one. " +
        "This page changes nothing."
      : ". wowlab's record of this character is no longer in your game folder; this page changes nothing.";
    line.textContent = (day ? "From your backup of " + day : "From your backup") + why;
    line.hidden = false;
    // A kept character is not in the game folder: no twink run (M22-06).
    byId("char-twink-panel").hidden = true;
    byId("char-talent-panel").hidden = true;
    byId("char-spells-panel").hidden = true; // M25-31
    byId("char-header").replaceChildren(charTitle(name));
    charSay("Reading " + name + " from your backup…", false);
    const params = { character: row.realm_folder + "/" + row.label, account: row.account, flavor: row.flavor };
    // Every flavor: the kept one need not be in the game folder.
    const reply = await runJson(["char", "kept"], params, true, true);
    if (seq !== character.seq) return;
    const report = reply.data;
    if (!report || !Array.isArray(report.kept)) {
      charError(byId("char-gear"), reply, "char kept");
      charSay("This character could not be read from your backup.", true);
      return;
    }
    const gear = report.gear;
    if (gear && typeof gear === "object" && Array.isArray(gear.slots) && Array.isArray(gear.empty_slots)) {
      character.gear = gear;
      drawCharHeader();
      drawCharSources(gear);
      drawGear(gear);
      drawDressing(gear.dressing);
      drawProfiles(gear.links, []);
      drawPurist(gear.purist);
    } else {
      const why = hubStr(report.gear_absent) ? shown(report.gear_absent) : "Your backup holds no gear for this character.";
      byId("char-gear").replaceChildren(charLine(why, "char-none"));
    }
    const history = report.history;
    if (history && typeof history === "object" && Array.isArray(history.rows)) {
      drawHistory(history);
    } else {
      byId("char-timeline").replaceChildren(charLine("No save of this character could be read.", "char-none"));
    }
    charSay("", false);
  }

  // Leaving a kept character for Keybinds: its keys are not read, so the
  // view goes back to the list's character.
  function leaveKept() {
    const at = character.entries.findIndex(readable);
    if (at < 0) {
      clearCharacter();
      return;
    }
    byId("char-picker").value = String(at);
    pickCharacter(character.entries[at]);
  }

  // ─── the gains, from `char history` ───

  // What a character gained by its newest save, when that save is from the
  // last seven days: against the last save before those days, else the
  // first of them. Levels first; else the equipped item level. "this week"
  // when the save compared with is from those days too, else its date.
  function gainOf(report) {
    if (!report || typeof report !== "object") return "";
    const rows = objects(report.rows).filter((r) => hubNum(r.saved_at_ns) !== null);
    if (rows.length < 2) return "";
    const newest = rows[rows.length - 1];
    const since = Date.now() - WEEK_MS;
    if (newest.saved_at_ns / 1e6 < since) return "";
    let base = null;
    for (const r of rows.slice(0, -1)) {
      if (r.saved_at_ns / 1e6 < since) base = r;
    }
    if (base === null) base = rows[0];
    const when = base.saved_at_ns / 1e6 >= since ? " this week" : " since " + playedDay(base.saved_at_ns);
    const levels = hubNum(newest.level) !== null && hubNum(base.level) !== null ? newest.level - base.level : 0;
    if (levels > 0) return "+" + count(levels, "level", "levels") + when;
    const was = hubNum(base.item_level);
    const is = hubNum(newest.item_level);
    if (was !== null && is !== null && Number((is - was).toFixed(1)) > 0) {
      return "+" + (is - was).toFixed(1) + " item level" + when;
    }
    return "";
  }

  // The characters whose gain is read: played in the last seven days (an
  // older newest save has no gain), most recent first, at most GAIN_RUNS.
  function gainRows(report) {
    const since = Date.now() - WEEK_MS;
    return objects(report.rows)
      .filter((r) => recorded(r) && hubNum(r.mtime_ns) !== null && r.mtime_ns / 1e6 >= since)
      .sort((a, b) => b.mtime_ns - a.mtime_ns)
      .slice(0, GAIN_RUNS);
  }

  // One `char history` run per character `gainRows` picks, one after the
  // other; each gain goes into its card as it comes. A run that fails
  // leaves its card without a gain.
  async function takeGains(report) {
    const seq = homeView.gainSeq;
    await (patchDay.reading || Promise.resolve());
    if (seq !== homeView.gainSeq) return;
    for (const row of gainRows(report)) {
      const params = { character: row.realm_folder + "/" + row.label, account: row.account };
      if (hubStr(row.flavor)) params.flavor = row.flavor;
      const reply = await runJson(["char", "history"], params, true, true);
      if (seq !== homeView.gainSeq) return;
      const gain = gainOf(reply.data);
      homeView.gains.set(rowKey(row), gain);
      const slot = homeView.slots.get(rowKey(row));
      if (slot) slot.textContent = gain;
    }
  }

  // Opens the install dialog on the roster (M25-02), which plans and
  // confirms `addon install` in place.
  function installAddon(opener) {
    if (!offeredCommands.some((c) => c && !c.excluded && samePath(c.path, ADDON_INSTALL))) {
      cardsSay("This page does not offer addon install: run wowlab addon install " + HOME_ADDON + " in a terminal.", true);
      return;
    }
    openAddonDialog(opener);
  }

  // ─── the patch-day card on the Account tab (M17-05, §19 CW-4) ───
  // Per flavor the hub's report lists: the addons `addons check` finds made
  // for another game version, needing an addon that will not load, or not
  // checkable, the SavedVariables files `sv list --unreadable` cannot read
  // as data (M16-131), and those `sv list --orphans` finds that no
  // installed addon declares. Every judgement is the commands'; the page
  // lays the lines out, counts the addons whose counted TOCs all match, and
  // says, from `addons check`'s own list, whether an orphan's addon is
  // installed at all. Each line's name opens the Explorer on its file.
  // Nothing here edits anything.

  const patchDay = {
    seq: 0, // the latest read; an earlier one still running draws nothing
    flavors: [], // per flavor folder, what the two runs said
    pending: null, // a path to show once the Explorer's tree is read
    reading: null, // the latest read, settled when it is done
  };
  // The sentence `sv list --orphans` prints with its list.
  const PATCH_DAY_REINSTALL =
    "If the addon is installed again it reads this file again, so deleting it loses those settings.";
  // The sentences `sv list --unreadable` prints with its list, their
  // unconfirmed part said as the card says it, once: the possible loss
  // (when a file the game loads was refused or not opened) and the copy
  // a backup keeps, the line for a file past wowlab's bounds, and the line
  // after a `.lua.bak` file's reason.
  const PATCH_DAY_UNREAD_LOSS =
    "If the game cannot load such a file either, whatever saved it (an addon, or the game's own interface) finds no saved settings, and most addons then start from their defaults; the game saves what it then holds over the file at the next logout or /reload";
  const PATCH_DAY_UNREAD_COPY =
    "wowlab snap create keeps a copy of each listed file, and of its .lua.bak, as it is now.";
  const PATCH_DAY_UNREAD_TOO_LARGE =
    "wowlab did not check a file past its limits; that says nothing about whether the game loads it.";
  const PATCH_DAY_UNREAD_BACKUP =
    "This is the game's backup copy, which it does not load; it is replaced at a later save";

  function patchDaySay(text, isError) {
    const node = byId("patch-day-status");
    announce(node, text, Boolean(isError));
    node.classList.toggle("error", Boolean(isError));
  }

  // Names are matched with ASCII letters folded and nothing else touched:
  // wowlab's own rule (`wtfconfig.fold_name`, which `addons check` and
  // `sv list --orphans` match addon names with).
  const patchDayFold = (name) => String(name).replace(/[A-Z]/g, (ch) => ch.toLowerCase());

  function patchDayRead(folder, check, orphans, unreadable) {
    const read = {
      flavor: folder, addons: null, interface: null, checkError: "", files: null, filesError: "",
      unread: null, unreadError: "", lists: [],
    };
    const report = check.data && typeof check.data === "object" ? check.data.check : null;
    if (report && typeof report === "object" && Array.isArray(report.addons)) {
      read.addons = objects(report.addons).filter((a) => typeof a.name === "string" && typeof a.path === "string");
      read.interface = hubNum(report.client_interface);
      // The AddOns.txt files read, for the table's On or off (M25-21).
      read.lists = objects(report.addons_txt).filter((l) => typeof l.account === "string" &&
        typeof l.realm_folder === "string" && typeof l.character_folder === "string");
      // The account's numbered-realm `<First>-<Second>` folders, by first name.
      read.firstNames = objects(report.first_names).filter((f) => typeof f.account === "string" &&
        typeof f.first_name === "string");
    } else {
      read.checkError = check.error ? shown(check.error) : "wowlab addons check printed something this page does not know.";
    }
    const listed = orphans.data;
    if (listed && typeof listed === "object" && listed.orphans === true && Array.isArray(listed.files)) {
      read.files = objects(listed.files).filter((f) => typeof f.path === "string" && f.path !== "");
    } else {
      read.filesError = orphans.error ? shown(orphans.error) : "wowlab sv list printed something this page does not know.";
    }
    const failed = unreadable.data;
    if (failed && typeof failed === "object" && failed.unreadable === true && Array.isArray(failed.read_failures)) {
      read.unread = objects(failed.read_failures)
        .filter((f) => typeof f.path === "string" && f.path !== "" && typeof f.reason === "string");
    } else {
      read.unreadError = unreadable.error ? shown(unreadable.error) : "wowlab sv list printed something this page does not know.";
    }
    return read;
  }

  // Reads every flavor the hub's report lists, one run at a time.
  // `patchDay.reading` settles when it is done, however it ends: the home's
  // gains wait for it.
  async function takePatchDay(report) {
    let settle = null;
    patchDay.reading = new Promise((resolve) => {
      settle = resolve;
    });
    try {
      await readPatchDay(report);
    } finally {
      settle();
    }
  }

  async function readPatchDay(report) {
    const seq = ++patchDay.seq;
    const folders = objects(report.flavors).map((f) => f.folder).filter((f) => typeof f === "string" && f !== "");
    patchDay.flavors = [];
    drawPatchDay();
    drawAddonsTable();
    if (!folders.length) {
      patchDaySay("wowlab found no flavor folder to check.", false);
      return;
    }
    patchDaySay("Checking addons and saved data…", false);
    const read = [];
    for (const folder of [...new Set(folders)]) {
      const check = await runJson(["addons", "check"], { flavor: folder }, false, true);
      const orphans = await runJson(["sv", "list"], { orphans: true, flavor: folder }, false, true);
      const unreadable = await runJson(["sv", "list"], { unreadable: true, flavor: folder }, false, true);
      if (seq !== patchDay.seq) return;
      read.push(patchDayRead(folder, check, orphans, unreadable));
    }
    patchDay.flavors = read;
    patchDaySay("", false);
    drawPatchDay();
    alone(addonsTableSay, () => drawAddonsTable());
    drawHomeStatus();
  }

  // A line: its name as a button that opens the Explorer on `path` (from
  // the flavor folder), then what is wrong, as text.
  function patchDayItem(flavor, name, path, text) {
    const item = make("li");
    item.className = "patch-day-item";
    const open = make("button", visible(name));
    open.type = "button";
    open.className = "patch-day-open";
    open.title = "Show " + visible(flavor + "/" + path) + " in the Explorer";
    open.addEventListener("click", () => patchDayOpen(flavor + "/" + path));
    item.appendChild(open);
    item.appendChild(make("span", text));
    return item;
  }

  function patchDayNote(box, text) {
    const note = make("p", text);
    note.className = "patch-day-note";
    box.appendChild(note);
  }

  function patchDayList(box, what, items, after) {
    if (!items.length) return;
    const head = make("p", what);
    head.className = "patch-day-what";
    box.appendChild(head);
    const list = make("ul");
    list.className = "patch-day-list";
    list.append(...items);
    box.appendChild(list);
    if (after) patchDayNote(box, after);
  }

  function patchDayToc(addon, file) {
    return typeof file === "string" && file !== "" ? addon.path + "/" + file : addon.path;
  }

  // The TOCs the client is taken to load (`counted_tocs`), as checked.
  function patchDayCounted(addon) {
    const names = texts(addon.counted_tocs);
    return objects(addon.tocs).filter((t) => names.includes(t.file));
  }

  // Current: the client loads a TOC of it, and every one it counts matches.
  function patchDayCurrent(addon) {
    const counted = patchDayCounted(addon);
    return addon.selection !== "no_toc" && counted.length > 0 &&
      counted.every((t) => t.interface_status === "matches");
  }

  const patchDayLate = (addon) => addon.out_of_date === true || addon.no_toc_for_client === true;

  // An addon made for another game version: the interfaces its TOC lists,
  // and the game's.
  function patchDayMade(read, addon) {
    const tocs = addon.out_of_date === true ? objects(addon.tocs).slice(0, 1) : patchDayCounted(addon);
    const numbers = [...new Set(tocs.flatMap((t) => (Array.isArray(t.interface_versions) ? t.interface_versions : [])
      .filter((n) => typeof n === "number" && Number.isFinite(n))))];
    const written = tocs.map((t) => t.interface).filter((v) => typeof v === "string" && v !== "").map(visible);
    const listed = numbers.length ? numbers.map(String) : written;
    const lists = listed.length
      ? " lists " + (listed.length === 1 ? "interface " : "interfaces ") + listed.join(", ")
      : " lists another interface";
    const game = String(read.interface);
    const older = numbers.length > 0 && read.interface !== null && numbers.every((n) => n < read.interface);
    const text = older
      ? lists + "; this game is " + game + ", so the game lists it as out of date."
      : lists + ", made for another game version; this game is " + game + ".";
    const file = addon.out_of_date === true && tocs.length ? tocs[0].file : null;
    return patchDayItem(read.flavor, addon.name, patchDayToc(addon, file), text);
  }

  // Why an addon that is neither current nor made for another version could
  // not be checked; null when the unknown interface is the only reason (the
  // block's first line says so).
  function patchDayUnchecked(read, addon) {
    if (addon.selection === "no_toc") {
      return patchDayItem(read.flavor, addon.name, addon.path,
        " has no TOC file named after its folder, so the game does not load it.");
    }
    const counted = patchDayCounted(addon);
    const unread = counted.find((t) => t.interface_status === "unread");
    if (unread) {
      const why = typeof unread.error === "string" && unread.error !== "" ? ": " + shown(unread.error) : "";
      return patchDayItem(read.flavor, addon.name, patchDayToc(addon, unread.file),
        " has a TOC file wowlab could not read" + why + ".");
    }
    const bare = counted.find((t) => t.interface_status === "none");
    if (bare) {
      // A TOC read in part may declare it after its file list, unseen.
      return patchDayItem(read.flavor, addon.name, patchDayToc(addon, bare.file),
        bare.partial === true ? " has no Interface line in the part of its TOC file wowlab read."
          : " has no Interface line in its TOC file.");
    }
    if (read.interface === null) return null;
    return patchDayItem(read.flavor, addon.name, addon.path, " could not be checked against this game.");
  }

  // An addon one of whose counted TOCs was too large to read whole: `addons
  // check` read only the lines before its file list (`partial`) and judged
  // it by them. The sentence is the CLI's.
  function patchDayPartial(read, addon) {
    const toc = patchDayCounted(addon).find((t) => t.partial === true);
    return patchDayItem(read.flavor, addon.name, patchDayToc(addon, toc ? toc.file : null),
      " has a TOC file too large to read whole; only the lines before its file list were read, " +
      "and anything it declares after them was not seen.");
  }

  // How many addons are current, when the game's interface is known.
  function patchDayCount(read, current, unchecked) {
    const all = read.addons.length;
    if (all === 0) return "No addons are installed.";
    if (current === all) {
      return all === 1 ? "Your one addon is current for this game version."
        : "All " + grouped(all) + " addons are current for this game version.";
    }
    const left = unchecked ? "; " + grouped(unchecked) + " could not be checked." : ".";
    return grouped(current) + " of " + grouped(all) + (all === 1 ? " addon is" : " addons are") +
      " current for this game version" + left;
  }

  function patchDayNeeds(read, addon) {
    const missing = texts(addon.missing_dependencies).map(visible);
    const unloadable = texts(addon.unloadable_dependencies).map(visible);
    const counted = texts(addon.counted_tocs);
    const parts = [];
    if (missing.length) {
      parts.push("needs " + missing.join(", ") + (missing.length === 1 ? ", which is not installed" : ", which are not installed"));
    }
    if (unloadable.length) {
      parts.push((parts.length ? "and " : "needs ") + unloadable.join(", ") +
        (unloadable.length === 1 ? ", which is installed but cannot load: its folder has no TOC file named after it"
          : ", which are installed but cannot load: their folders have no TOC file named after them"));
    }
    return patchDayItem(read.flavor, addon.name, patchDayToc(addon, counted[0]), " " + parts.join(" ") + ".");
  }

  function patchDayOrphan(read, file) {
    const name = typeof file.addon === "string" ? file.addon : "";
    let why;
    if (read.addons === null || !name) {
      why = "no installed addon declares it.";
    } else {
      const folder = read.addons.find((a) => patchDayFold(a.name) === patchDayFold(name));
      const scope = file.scope === "character" ? "per-character" : "account-wide";
      why = folder
        ? visible(folder.name) + " is installed but does not declare " + scope + " saved data."
        : "no addon named " + visible(name) + " is installed.";
    }
    const size = hubNum(file.size) === null ? "" : " (" + pluralWord(file.size, " byte") + ")";
    const previous = file.backup === true ? ", the previous save" : "";
    return patchDayItem(read.flavor, file.path, file.path, size + previous + ": " + why);
  }

  // A file `sv list --unreadable` could not read, with its reason.
  // "(not yet confirmed)" the first time the card says it, else nothing.
  function patchDayUnsure(card) {
    const unsure = card.unconfirmed ? "" : " (not yet confirmed)";
    card.unconfirmed = true;
    return unsure;
  }

  function patchDayUnread(read, failure, card) {
    const backup = failure.backup === true ? " " + PATCH_DAY_UNREAD_BACKUP + patchDayUnsure(card) + "." : "";
    return patchDayItem(read.flavor, failure.path, failure.path, ": " + shown(failure.reason) + "." + backup);
  }

  // The list's one caveat, by `sv list --unreadable`'s rule.
  function patchDayUnreadNote(unread, card) {
    if (unread.some((f) => f.backup !== true && (f.kind === "refused" || f.kind === "not_opened"))) {
      return PATCH_DAY_UNREAD_LOSS + patchDayUnsure(card) + ". " + PATCH_DAY_UNREAD_COPY;
    }
    return unread.some((f) => f.kind === "too_large") ? PATCH_DAY_UNREAD_TOO_LARGE : null;
  }

  // `card.unconfirmed`: whether "(not yet confirmed)" was already said on
  // the card; it is said once, on the first block that needs it.
  function patchDayBlock(read, several, card) {
    const item = make("li");
    if (several) item.appendChild(make("h4", visible(read.flavor)));
    // The unknown interface first, whatever else is listed. (`addons check`'s
    // other caveat is about the characters it shows, which the card does not.)
    if (read.addons !== null && read.interface === null) {
      patchDayNote(item, "wowlab cannot tell which addons are out of date: it cannot work out this game's interface version.");
    }
    const addons = read.addons || [];
    const late = addons.filter(patchDayLate);
    const needy = addons.filter((a) =>
      texts(a.missing_dependencies).length > 0 || texts(a.unloadable_dependencies).length > 0);
    const current = addons.filter(patchDayCurrent);
    const unchecked = addons.filter((a) => !patchDayCurrent(a) && !patchDayLate(a));
    const files = read.files || [];
    for (const error of [read.checkError, read.unreadError, read.filesError]) {
      if (!error) continue;
      const said = make("p", error);
      said.className = "patch-day-error";
      item.appendChild(said);
    }
    if (read.addons !== null && read.interface !== null) {
      const summary = make("p", patchDayCount(read, current.length, unchecked.length));
      summary.className = "patch-day-clear";
      item.appendChild(summary);
    }
    if (late.length) {
      const unsure = card.unconfirmed ? "" : " (not yet confirmed)";
      card.unconfirmed = true;
      patchDayList(item, "Made for another game version",
        late.map((a) => addonFix(patchDayMade(read, a), addonStateButton(read, a))),
        'The game skips these unless "Load out of date AddOns" is ticked in its AddOns list' + unsure + ".");
      item.appendChild(addonFixLine(addonButton("Load out of date addons",
        "Set the game's 'Load out of date AddOns' setting (not yet confirmed for this game)",
        (b) => openOutOfDate(b, read.flavor))));
    }
    patchDayList(item, "Needs an addon that will not load", needy.map((a) => addonFix(patchDayNeeds(read, a),
      addonButton("Where to get it", "What " + visible(a.name) + " needs, and where to look for it",
        (b) => openAddonPage(b, read.flavor, a.name, texts(a.missing_dependencies), texts(a.unloadable_dependencies))))));
    patchDayList(item, "Could not be checked",
      unchecked.map((a) => patchDayUnchecked(read, a)).filter((line) => line !== null));
    const partial = addons.filter((a) => patchDayCounted(a).some((t) => t.partial === true));
    patchDayList(item, "TOC files read in part", partial.map((a) => patchDayPartial(read, a)));
    const unread = read.unread || [];
    if (unread.length) {
      const lines = unread.map((f) => patchDayUnread(read, f, card));
      patchDayList(item, "Saved data wowlab could not read", lines, patchDayUnreadNote(unread, card));
    }
    const removable = new Set();
    patchDayList(item, "Saved data no installed addon declares", files.map((f) => {
      const line = patchDayOrphan(read, f);
      const name = typeof f.addon === "string" && f.addon !== "" ? f.addon : null;
      if (name === null || removable.has(patchDayFold(name))) return line;
      removable.add(patchDayFold(name));
      return addonFix(line, addonButton("Remove", "Remove every file of " + visible(name) + "'s saved data listed here",
        (b) => openOrphans(b, read.flavor, name)));
    }), PATCH_DAY_REINSTALL);
    if (files.length) {
      item.appendChild(addonFixLine(addonButton("Remove all of them", "Remove every file listed here",
        (b) => openOrphans(b, read.flavor, null))));
    }
    return item;
  }

  // Every flavor read (the roster's flavor filter went with its table, M25-01).
  function drawPatchDay() {
    const several = patchDay.flavors.length > 1;
    const card = { unconfirmed: false };
    byId("patch-day-lines").replaceChildren(...patchDay.flavors.map((r) => patchDayBlock(r, several, card)));
  }

  // Opens the Explorer on a path from the install root; before its tree is
  // read, once it is.
  function patchDayOpen(key) {
    showTab("explorer");
    if (!explorer.root) {
      patchDay.pending = key;
      return;
    }
    patchDayReveal(key);
  }

  function patchDayTreeRead() {
    const key = patchDay.pending;
    patchDay.pending = null;
    if (key !== null && tabShown === "explorer") patchDayReveal(key);
  }

  // The deepest node of the tree on the way to `key`, opened and picked.
  function patchDayReveal(key) {
    let treeNode = explorer.root;
    for (const part of key.split("/")) {
      const child = treeNode.index.get(part);
      if (!child) break;
      treeNode = child;
    }
    const parts = treeNode.path ? treeNode.path.split("/") : [];
    explorer.open.add("");
    for (let at = 1; at < parts.length; at++) {
      const above = parts.slice(0, at).join("/");
      explorer.open.add(above);
      explorer.closedWhileFiltering.delete(above);
    }
    drawTree();
    if (treeNode.path !== key) {
      explorerSay("The Explorer does not list " + visible(key) + "; it shows the nearest folder it lists.", false);
    }
    select(treeNode);
  }

  // ─── backups on the Account tab (M17-04, §19 CW-3) ───
  // One line per flavor the hub's report lists (`backups`): how old the
  // newest backup is, and, when the report says the game updated since it,
  // the prompt to take one. Take a backup now runs `snap create` for that flavor,
  // named with --flavor, which writes only into wowlab's own store, then
  // `snap diff` against the backup the line named, whose plan lines (each
  // key, macro and CVar by name) are shown as the CLI printed them. Restore
  // opens the Commands tab on `snap restore` with the backup's id filled
  // in: the plan and Confirm are that tab's, unchanged. Which snapshot is a
  // backup, and whether the game updated, are the report's; the page only
  // says how long ago a time was.

  const backup = {
    lines: [], // the report's `backups`, each line as the page last drew it
    error: "", // the report's `backup_error`
    busy: false, // a Take a backup now in progress; every button waits for it
    // A run from the Commands tab ended since the hub's report was read: it
    // may have taken a snapshot (snap create, or the one taken before a
    // change) or changed the install, so the Account tab reads it again.
    stale: false,
  };

  // `homeText` goes on the home's backup card (M18-04): its own words, with
  // no folder, path or snapshot id. Without one the card says nothing, so a
  // sentence of Backups never reaches the home by default.
  function backupSay(text, isError, homeText) {
    const node = byId("backup-status");
    announce(node, text, Boolean(isError));
    node.classList.toggle("error", Boolean(isError));
    const card = byId("home-backup-status");
    announce(card, homeText === undefined ? "" : homeText, Boolean(isError));
    card.classList.toggle("error", Boolean(isError));
  }

  function takeBackups(report) {
    const lines = Array.isArray(report.backups) ? report.backups : [];
    backup.lines = lines.filter((b) => b && typeof b === "object" && typeof b.flavor === "string" && b.flavor !== "");
    backup.error = typeof report.backup_error === "string" ? report.backup_error : "";
    // The home's card says it in its own words, with no path (M18-04).
    if (backup.error) backupSay(shown(backup.error), true, "");
    drawBackups();
  }

  // How long ago an ISO 8601 time was, in words ("18 hours ago"), or null.
  function backupAgeWords(iso) {
    const at = typeof iso === "string" ? Date.parse(iso) : NaN;
    if (Number.isNaN(at)) return null;
    const minutes = Math.floor(Math.max(0, Date.now() - at) / 60000);
    if (minutes < 1) return "just now";
    if (minutes < 60) return count(minutes, "minute", "minutes") + " ago";
    if (minutes < 48 * 60) return count(Math.floor(minutes / 60), "hour", "hours") + " ago";
    return count(Math.floor(minutes / 1440), "day", "days") + " ago";
  }

  // The same, then the local time.
  function backupAge(iso) {
    const words = backupAgeWords(iso);
    return words === null ? null : words + " (" + localTime(Date.parse(iso) * 1e6) + ")";
  }

  function backupLine(line, several) {
    const item = make("li");
    item.className = "backup-line";
    const where = several ? visible(line.flavor) + ": " : "";
    let text;
    if (hubStr(line.snapshot_id)) {
      const age = backupAge(line.created_at);
      text = where + "Last backup " + (age || "at a time wowlab cannot read");
      if (hubStr(line.snapshot_version)) text += ", taken on version " + visible(line.snapshot_version);
      text += ".";
    } else {
      text = where + "No backup yet.";
    }
    item.appendChild(make("span", text));
    if (line.game_updated === true) {
      const now = hubStr(line.version) ? ": it is now version " + visible(line.version) : "";
      const prompt = make("strong", " The game updated since your last backup" + now + ".");
      prompt.className = "backup-updated";
      item.appendChild(prompt);
    }
    const actions = make("span");
    actions.className = "backup-actions";
    const take = make("button", "Take a backup now");
    take.type = "button";
    take.className = "backup-now";
    if (several) take.title = "Take a backup of " + visible(line.flavor);
    take.disabled = backup.busy;
    take.addEventListener("click", () => backUp(line));
    actions.appendChild(take);
    if (hubStr(line.snapshot_id)) {
      const restore = make("button", "Restore this backup…");
      restore.type = "button";
      restore.className = "backup-restore";
      restore.title = "Opens the Commands tab, where you see what restoring would change before anything does";
      restore.disabled = backup.busy;
      restore.addEventListener("click", () => restoreBackup(line));
      actions.appendChild(restore);
    }
    item.appendChild(actions);
    return item;
  }

  // One line per flavor.
  function drawBackups() {
    const box = byId("backup-lines");
    const several = backup.lines.length > 1;
    box.replaceChildren(...backup.lines.map((b) => backupLine(b, several)));
    drawUndo();
    drawHomeStatus();
  }

  async function backUp(line) {
    if (backup.busy) return;
    backup.busy = true;
    drawBackups();
    const diff = byId("backup-diff");
    diff.hidden = true;
    diff.textContent = "";
    const name = visible(line.flavor);
    try {
      backupSay("Backing up " + name + "…", false, "Backing up…");
      const made = await runJson(["snap", "create"], { flavor: line.flavor }, false, true);
      const manifest = made.data;
      if (!manifest || typeof manifest !== "object" || !hubStr(manifest.id)) {
        backupSay(made.error ? shown(made.error) : "wowlab snap create printed something this page does not know.", true,
          HOME_BACKUP_FAILED);
        return;
      }
      const before = hubStr(line.snapshot_id);
      // The line names the backup just taken, as its manifest records it.
      line.snapshot_id = manifest.id;
      line.created_at = manifest.created_at;
      line.snapshot_version = hubStr(manifest.flavor_version);
      line.game_updated = false;
      // What snap create said beside its report: that wowlab could not tell
      // whether the client was closed, so saved data is as of its last
      // logout or /reload.
      const said = made.note ? " " + shown(made.note) : "";
      const done = "Backed up " + name + " as " + visible(manifest.id) + "." + said;
      // The home's card names no folder and no id (M18-04).
      // snap create's note is its own text, which may name a path: the
      // card only says that Backups has it.
      const homeDone = "Backed up just now." + (said ? " Backups has a note about it." : "");
      if (!before) {
        backupSay(done + " It is the first backup of " + name + " here, so there is nothing to compare it with.", false,
          homeDone);
        return;
      }
      const changes = await runJson(["snap", "diff"], { a: before, b: manifest.id }, false, true);
      const lines = changes.data && Array.isArray(changes.data.plan_lines)
        ? changes.data.plan_lines.filter((l) => typeof l === "string")
        : null;
      if (lines === null) {
        const why = changes.error ? shown(changes.error) : "wowlab snap diff printed something this page does not know.";
        backupSay(done + " What changed since the previous backup cannot be shown: " + why, true,
          homeDone + " What changed cannot be shown; Backups says why.");
        return;
      }
      diff.textContent = lines.map(shown).join("\n");
      diff.hidden = lines.length === 0;
      backupSay(done + " What changed since the previous backup:", false,
        homeDone + (lines.length ? " Backups shows what changed since the previous one." : ""));
    } finally {
      backup.busy = false;
      drawBackups();
    }
  }

  // Opens the Commands tab on `snap restore` with the backup's id: the
  // player asks for the plan there, and Confirm runs it, as for any change.
  function restoreBackup(line) {
    const button = Array.from(byId("commands").querySelectorAll("button"))
      .find((b) => b.textContent === "snap restore" && !b.disabled);
    if (!button) {
      backupSay("This page does not offer snap restore: run wowlab snap restore " + visible(line.snapshot_id) + " in a terminal.", true,
        HOME_RESTORE_UNOFFERED);
      return;
    }
    button.click();
    const field = inputs.find((entry) => entry.param.name === "snapshot_id");
    if (field) field.input.value = line.snapshot_id;
    showTab("commands");
    byId("run").focus();
  }

  // Opens the Commands tab on `undo`, which takes back the most recent
  // change wowlab made: the player asks for the plan there, and Confirm
  // runs it, as for any change. It names nothing, so no field is filled in.
  function undoLastChange() {
    const button = Array.from(byId("commands").querySelectorAll("button"))
      .find((b) => b.textContent === "undo" && !b.disabled);
    if (!button) {
      backupSay("This page does not offer undo: run wowlab undo in a terminal.", true);
      return;
    }
    button.click();
    showTab("commands");
    byId("run").focus();
  }

  // Undo waits for a backup in progress, and for the command list, whose
  // form it opens: it starts disabled in the page.
  function drawUndo() {
    byId("backup-undo").disabled = backup.busy || offeredCommands.length === 0;
  }

  byId("backup-undo").addEventListener("click", () => {
    if (!backup.busy) undoLastChange();
  });

  // ─── the command list ───

  function field(param) {
    const box = make("div");
    box.className = "field";
    const id = "param-" + param.name;
    const label = make("label", param.label);
    label.htmlFor = id;
    let input;
    if (param.kind === "flag") {
      input = make("input");
      input.type = "checkbox";
    } else if (param.multiple) {
      input = make("textarea");
      input.rows = 3;
      input.placeholder = "one value per line";
    } else {
      input = make("input");
      input.type = "text";
    }
    // A field the command declares required is marked in its label, which
    // is its accessible name, and as `required`, which a screen reader
    // announces; it is checked before Run (`missing`).
    if (param.required && param.kind !== "flag") {
      input.required = true;
      label.appendChild(make("span", " (required)"));
    }
    input.id = id;
    box.appendChild(label);
    box.appendChild(input);
    if (param.help) box.appendChild(make("small", param.help));
    inputs.push({ param: param, input: input, box: box });
    return box;
  }

  // ─── the addons table (M25-21) ───
  // Per flavor the hub's report lists, one table of every addon folder:
  // its name, version, where it came from, its status, its size, when a
  // file in it last changed, and what can be done with it. The rows are
  // `addons check`'s (the patch-day reads); the source and the size are
  // `addons list`'s (the sources reads), drawn when that read is in. Every
  // judgement is the commands'; the page sorts them into chips.
  //
  // Each fix is a command with a plan: the panel below the table runs the
  // plan run (the server, never the page, adds the answer to its question), shows
  // the server's plan lines and Confirm, and Confirm runs the plan's own
  // command and parameters with the server's one-time token. Turning an
  // addon off or on for a character (`addons disable|enable`), removing
  // saved data no addon declares (`sv remove-orphans`) and the game's
  // "Load out of date AddOns" box (`cvar set checkAddonVersion`) write into
  // the game folder through wowlab's one writer, after a snapshot, and `wowlab
  // undo` reverses each. A backup is a profile (`profile save`, which writes
  // only into wowlab's own store); a restore is `profile apply`, through
  // the same plan and Confirm. Installing a missing dependency is not done
  // here yet: the panel links to the page of the addon that needs it, when
  // an addon app recorded one on a site the page may link to.

  const ADDONS_DISABLE = ["addons", "disable"];
  const ADDONS_ENABLE = ["addons", "enable"];
  const ADDONS_ORPHANS = ["sv", "remove-orphans"];
  const ADDONS_CVAR = ["cvar", "set"];
  const ADDONS_SV_LIST = ["sv", "list"];
  const ADDONS_SAVE = ["profile", "save"];
  const ADDONS_PROFILES = ["profile", "list"];
  const ADDONS_PROFILE = ["profile", "show"];
  const ADDONS_APPLY = ["profile", "apply"];
  // M25-25: a row's Update… asks GitHub (`addons updates`), then plans one
  // release (`addons install`, its archive fetched then and kept in
  // wowlab's data folder); Update all… plans `addons update --all`; a pin
  // (`addons pin`) writes only wowlab's own data, so it runs directly.
  const ADDONS_UPDATES = ["addons", "updates"];
  const ADDONS_INSTALL = ["addons", "install"];
  const ADDONS_UPDATE = ["addons", "update"];
  const ADDONS_PIN = ["addons", "pin"];
  // What `addons updates` found for the addon, in the panel's words.
  const ADDON_UPDATE_STATES = {
    up_to_date: "It is up to date",
    differs: "Its version differs from the latest release",
    unknown: "Its TOC file gives no version to compare",
    no_release: "Its repository lists no release",
    not_found: "GitHub has no public repository by that name",
    rate_limited: "GitHub refused for now (its limit on requests); try again later",
    key_refused: "GitHub refused the kept token",
    refused: "wowlab refused GitHub's answer",
    unavailable: "wowlab could not ask GitHub",
    not_asked: "GitHub was not asked",
    no_source: "No GitHub repository is known for it",
    ambiguous: "Its TOC files name more than one GitHub repository",
  };
  // The game's "Load out of date AddOns" box: 0 is ticked.
  const ADDONS_OUT_OF_DATE = { name: "checkAddonVersion", value: "0" };
  // A backup's profile name: `addon-<folder>-<time>` for one addon,
  // `addons-<time>` for all of them (profile names: a letter or digit, then
  // letters, digits, `.`, `_`, `-`; 64 at most).
  const ADDONS_ONE = "addon-";
  const ADDONS_ALL = "addons-";
  const ADDONS_PRESET = "addons";
  // At most this many of one addon's backups are looked into for Restore.
  const ADDONS_RESTORE_MAX = 10;
  // The sites an addon app's record may name as an addon's page, with the
  // name the page says (`link_sites.toml`'s sites of those origins).
  const ADDON_PAGE_SITES = [["curseforge", "CurseForge"], ["wago", "Wago"]];
  const ADDONS_SAID = "wowlab printed something this page does not know.";

  // Further status chips, beside the ones below: each a function of the
  // flavor's read and one addon of `addons check`, giving null or
  // { kind, text, title }. The row draws them after the others; OK is
  // decided by `addons check` alone.
  const ADDON_EXTRA_CHIPS = [addonScanChip];

  // The scan of each addon's files (`addons scan`, M25-54): every Lua file
  // and TOC read as text, never run, each thing worth a look flagged with
  // its file and line. It runs only when the player clicks Scan the addons,
  // never when the page opens: a whole scan took about 20 seconds on the
  // owner's install. Per flavor: { busy, report, at, took }. A confirmed
  // restore, addon install or its undo drops every scan (`dropAddonScans`),
  // as each may change the files.
  const ADDONS_SCAN = ["addons", "scan"];
  const addonScans = new Map();
  // Each kind of flag in words, as the command's text output says it.
  const ADDON_FLAG_WORDS = {
    runs_text_as_code: "runs text as code",
    long_line: "very long lines",
    escaped_text: "escaped text",
    encoded_blob: "packed data",
    send_from_timer: "sends from a timer",
    onupdate_every_frame: "works every frame",
    sets_global: "sets globals",
    toc_file_missing: "TOC names a missing file",
    api_not_documented: "API not in the documentation",
  };
  // Kinds a data or database addon holds by its nature (domain review).
  const ADDON_FLAG_USUAL = new Set(["long_line", "encoded_blob"]);
  const ADDON_FLAG_USUAL_WORDS = " (usual in a data or database addon)";
  const ADDON_SCAN_PARTIAL = "Part of the folder was not read: a link, which is never followed, " +
    "a folder wowlab could not open, or more than it reads in one folder.";

  const addonFlagWord = (kind) =>
    Object.prototype.hasOwnProperty.call(ADDON_FLAG_WORDS, kind) ? ADDON_FLAG_WORDS[kind] : visible(String(kind));

  // The report's notes, which `addons scan` lists in a fixed order: the
  // API check left out (only when it was), what a flag is, what the scan
  // reads, and why a flagged call may still work.
  function addonScanNotes(report) {
    const notes = texts(report.notes);
    const [flags, limits, api] = notes.length >= 3 ? notes.slice(-3) : [null, null, null];
    return { noApi: notes.length > 3 ? notes[0] : null, flags: flags, limits: limits, api: api };
  }

  // Whether the scan checked calls against the game's API documentation.
  const addonApiRead = (report) => Boolean(report.scan.api) && report.scan.api.state === "read";

  // The scan's entry for one addon of the flavor's read, once it is in.
  function addonScanOf(read, addon) {
    const scan = addonScans.get(read.flavor);
    if (!scan || !scan.report) return null;
    const all = objects(scan.report.scan.addons);
    const health = all.find((a) => a.name === addon.name) ||
      all.find((a) => patchDayFold(a.name) === patchDayFold(addon.name)) || null;
    return health ? { health: health, scan: scan } : null;
  }

  // Every kind of flag the scan found in one addon: [kind, count].
  function addonFlagCounts(health) {
    const counts = health && health.counts && typeof health.counts === "object" ? health.counts : {};
    return Object.entries(counts).filter(([, n]) => hubNum(n) !== null && n > 0);
  }

  const addonFlagTotal = (health) => addonFlagCounts(health).reduce((sum, [, n]) => sum + n, 0);
  const addonScanPartial = (health) => health.walk_incomplete === true || objects(health.not_scanned).length > 0;
  const addonScanAt = (scan) => "Scanned at " + scan.at + ".";

  // The chip counts the kinds of flag, not the lines: one database addon
  // holds thousands of long lines.
  function addonScanChip(read, addon) {
    const found = addonScanOf(read, addon);
    if (!found) return null;
    const { health, scan } = found;
    const counts = addonFlagCounts(health);
    const partial = addonScanPartial(health);
    if (counts.length) {
      return { kind: "flagged", text: pluralWord(counts.length, " kind") + " of flag",
        title: "Worth a look, not a verdict: " + counts.map(([k, n]) => addonFlagWord(k) + " " + grouped(n) +
          (ADDON_FLAG_USUAL.has(k) ? ADDON_FLAG_USUAL_WORDS : "")).join(", ") + "." +
          (partial ? " Part of the folder was not read." : "") + " " + addonScanAt(scan) };
    }
    if (partial) {
      return { kind: "partial", text: "Partly read",
        title: "Nothing flagged in what the scan could read; the row's detail says what it could not. " + addonScanAt(scan) };
    }
    const api = addonApiRead(scan.report);
    return { kind: "clean", text: api ? "Lua and TOC: nothing flagged" : "Lua and TOC: nothing flagged, calls not checked",
      title: "The scan read its " + pluralWord(hubNum(health.files_scanned) || 0, " Lua file") +
        " and its TOC files as text and flagged nothing in them; it does not read XML files, and it cannot tell " +
        "whether the addon works." + (api ? "" : " Calls were not checked against the game's API documentation.") +
        " " + addonScanAt(scan) };
  }

  // The row's detail: what the scan flagged, each with its file and line,
  // what it could not read, and what the scan reads at all.
  function addonScanDetail(read, addon) {
    const found = addonScanOf(read, addon);
    if (!found) return null;
    const { health, scan } = found;
    const flags = objects(health.flags);
    const skipped = objects(health.not_scanned);
    const partial = addonScanPartial(health);
    if (!flags.length && !partial) return null;
    const box = make("details");
    box.className = "addon-flags";
    box.appendChild(make("summary", flags.length ? "What the scan flagged" : "What the scan could not read"));
    const list = make("ul");
    for (const flag of flags) {
      const line = hubNum(flag.line);
      list.appendChild(make("li", addonFlagWord(flag.kind) + ": " + visible(String(flag.file)) +
        (line === null ? "" : ":" + line) + ", " + visible(String(flag.detail)) +
        (ADDON_FLAG_USUAL.has(flag.kind) ? ADDON_FLAG_USUAL_WORDS : "")));
    }
    const total = addonFlagTotal(health);
    if (total > flags.length) list.appendChild(make("li", "and " + grouped(total - flags.length) + " more of the same kinds"));
    for (const file of skipped) {
      list.appendChild(make("li", "Not read: " + visible(String(file.file)) + ", " + visible(String(file.reason))));
    }
    if (health.walk_incomplete === true) list.appendChild(make("li", ADDON_SCAN_PARTIAL));
    box.appendChild(list);
    const limits = addonScanNotes(scan.report).limits;
    if (limits) {
      const said = make("p", shown(limits));
      said.className = "addon-flags-limits";
      box.appendChild(said);
    }
    return box;
  }

  // "19 seconds", from milliseconds; "less than a second" below one.
  function addonScanTime(ms) {
    const seconds = Math.round(ms / 1000);
    return seconds < 1 ? "less than a second" : pluralWord(seconds, " second");
  }

  // "14:05", the local time now.
  function addonClock() {
    const now = new Date();
    const two = (n) => String(n).padStart(2, "0");
    return two(now.getHours()) + ":" + two(now.getMinutes());
  }

  // The one caveat under a scan, picked as the command picks it: the API
  // check left out (with why), else why a flagged call may still work when
  // one was flagged, else what a flag is.
  function addonScanCaveat(report) {
    const notes = addonScanNotes(report);
    if (!addonApiRead(report)) {
      const why = report.scan.api && hubStr(report.scan.api.reason) ? report.scan.api.reason : null;
      if (notes.noApi === null) return why;
      const said = notes.noApi.replace(/\s*\(--json says why\)/, "");
      return why ? said.replace(/\.$/, "") + " (" + why + ")." : said;
    }
    const flaggedCall = objects(report.scan.addons).some((a) => addonFlagCounts(a).some(([k]) => k === "api_not_documented"));
    return flaggedCall ? notes.api : notes.flags;
  }

  // After a change that may touch the addons' files: every scan goes, and
  // its line under the table with it.
  function dropAddonScans() {
    if (!addonScans.size) return;
    addonScans.clear();
    addonsTableSay("", false);
  }

  // The click: one scan of a flavor's addons at a time, its time measured
  // here, around the run.
  async function scanAddons(opener, flavor, several) {
    const held = addonScans.get(flavor);
    if (held && held.busy) return;
    const scan = { busy: true, report: null, at: "", took: 0 };
    addonScans.set(flavor, scan);
    opener.disabled = true;
    const where = several ? " of " + visible(flavor) : "";
    addonsTableSay("Scanning the addons" + where + "… It reads every Lua file, so it can take a minute.", false);
    const started = Date.now();
    const got = await runJson(ADDONS_SCAN, { flavor: flavor }, false, true);
    const took = Date.now() - started;
    if (addonScans.get(flavor) !== scan) {
      // Dropped while it ran: its "Scanning" line goes too, unless another
      // scan is under way.
      if (![...addonScans.values()].some((s) => s.busy)) addonsTableSay("", false);
      return;
    }
    scan.busy = false;
    const data = got.data;
    if (got.error || !data || !data.scan || !Array.isArray(data.scan.addons)) {
      addonScans.delete(flavor);
      addonsTableSay(got.error ? shown(got.error) : ADDONS_SAID, true);
      drawAddonsTable();
      return;
    }
    scan.report = data;
    scan.at = addonClock();
    scan.took = took;
    drawAddonsTable();
    const addons = objects(data.scan.addons);
    const flagged = addons.filter((a) => addonFlagTotal(a) > 0).length;
    const caveat = addonScanCaveat(data);
    addonsTableSay("Scanned at " + scan.at + ", in " + addonScanTime(took) + ": " + pluralWord(addons.length, " addon") +
      where + ", " + (flagged ? grouped(flagged) + " with flags." : "nothing flagged.") +
      (caveat ? " " + shown(caveat) : ""), false);
  }

  const addonsAct = {
    seq: 0, // the latest plan or read; an earlier one draws nothing
    kind: null, // what the panel is for: "state", "orphans", "cvar", "restore", "backup", "page"
    flavor: null,
    addon: null, // the addon folder's name, when it is one addon's
    choices: [], // what the pick offers: { label, command, params }
    pending: null, // the plan Confirm would run: { command, params, token }
    busy: false, // a confirmed run or a backup is in flight
    opener: null, // the button that opened the panel, focused again on Close
  };

  function addonsTableSay(text, isError) {
    const node = byId("addons-table-status");
    announce(node, text, Boolean(isError));
    node.classList.toggle("error", Boolean(isError));
  }

  function addonsActSay(text, isError) {
    const node = byId("addons-act-status");
    announce(node, text, Boolean(isError));
    node.classList.toggle("error", Boolean(isError));
  }

  // A TOC title without the game's colour escapes, as `addons list` shows it.
  const addonTitle = (text) => String(text).replace(/\|c[0-9A-Fa-f]{8}|\|r/g, "");

  // The version its TOC gives: a counted TOC's first, else any TOC's.
  function addonVersion(addon) {
    for (const toc of [...patchDayCounted(addon), ...objects(addon.tocs)]) {
      if (hubStr(toc.version)) return toc.version;
    }
    return null;
  }

  // Its title, when a TOC gives one that is not the folder's name.
  function addonTitleOf(addon) {
    for (const toc of [...patchDayCounted(addon), ...objects(addon.tocs)]) {
      if (hubStr(toc.title)) {
        const title = addonTitle(toc.title).trim();
        return title && title !== addon.name ? title : null;
      }
    }
    return null;
  }

  // Sizes as a file browser writes them, from bytes, by thousands.
  function addonSize(bytes) {
    if (bytes < 1000) return pluralWord(bytes, " byte");
    const units = ["KB", "MB", "GB", "TB"];
    let value = bytes / 1000;
    let at = 0;
    while (value >= 1000 && at < units.length - 1) {
      value /= 1000;
      at += 1;
    }
    return (value < 10 ? value.toFixed(1) : String(Math.round(value))) + " " + units[at];
  }

  // The chips of one addon: what `addons check` found, in the order a
  // player fixes them; OK when it found nothing.
  function addonChips(read, addon) {
    const chips = [];
    const counted = patchDayCounted(addon);
    // Error is only a folder the game does not load; a TOC wowlab could not
    // read is one it cannot check, as the Issues card says.
    if (addon.selection === "no_toc") {
      chips.push({ kind: "error", text: "Error", title: "It has no TOC file named after its folder, so the game does not load it" });
    } else if (counted.some((t) => t.interface_status === "unread")) {
      chips.push({ kind: "unchecked", text: "Can't be checked", title: "wowlab could not read its TOC file" });
    }
    const missing = texts(addon.missing_dependencies);
    const unloadable = texts(addon.unloadable_dependencies);
    if (missing.length || unloadable.length) {
      chips.push({ kind: "needs", text: "Missing dependency",
        title: "Needs " + [...missing, ...unloadable].map(visible).join(", ") + ", which will not load" });
    }
    if (patchDayLate(addon)) {
      chips.push({ kind: "late", text: "Made for another version",
        title: addon.no_toc_for_client === true ? "None of its TOC files lists this game's interface"
          : "Its TOC file lists another interface than this game's" });
    }
    if (!chips.length && !patchDayCurrent(addon)) {
      chips.push({ kind: "unchecked", text: "Can't be checked",
        title: read.interface === null ? "wowlab cannot work out this game's interface version"
          : "Its TOC file gives no interface wowlab could compare" });
    }
    if (!chips.length) {
      chips.push({ kind: "ok", text: "OK",
        title: "Its TOC matches this game's interface, and every addon it requires is installed" });
    }
    for (const more of ADDON_EXTRA_CHIPS) {
      const chip = more(read, addon);
      if (chip && typeof chip.text === "string" && chip.text) chips.push(chip);
    }
    return chips;
  }

  function addonChip(chip) {
    const node = make("span", chip.text);
    node.className = "addon-chip addon-chip-" + (/^[a-z]+$/.test(String(chip.kind)) ? chip.kind : "other");
    if (typeof chip.title === "string") node.title = chip.title;
    return node;
  }

  // The `addons list` read of a flavor, once it is in.
  function addonsSourcesOf(flavor) {
    return sources.flavors.find((s) => s.flavor === flavor && !s.error) || null;
  }

  // The records an addon app keeps of a folder here.
  function addonRecords(listed, name) {
    if (!listed) return [];
    const folder = listed.folders.find((f) => f.folder === name);
    if (!folder) return [];
    return objects(folder.claims).map((c) =>
      listed.records.find((r) => r.manager === c.manager && r.record_id === c.record_id)).filter(Boolean);
  }

  // Where it came from, in words: the site and the app, wowlab's own, or
  // neither list.
  function addonSource(listed, name) {
    if (!listed) return "";
    const folder = listed.folders.find((f) => f.folder === name);
    if (!folder) return "";
    if (folder.lab_addon === true) return "wowlab";
    const records = addonRecords(listed, name);
    if (records.length) {
      return [...new Set(records.map((r) => {
        const app = sourcesApp(r);
        const site = r.provider_known !== false && hubStr(r.provider) ? visible(r.provider) : null;
        return site && site !== app ? site + " (" + app + ")" : app;
      }))].join(", ");
    }
    return folder.unclaimed === true ? "By hand or another app" : "";
  }

  function addonSizeOf(listed, name) {
    if (!listed) return null;
    return listed.sizes.find((s) => s.folder === name) || null;
  }

  // The characters whose AddOns.txt wowlab read, with this addon's state there.
  function addonCharacters(read, addon) {
    const lists = (read.lists || []).filter((l) => !hubStr(l.error));
    return lists.map((l) => {
      const state = objects(addon.characters).find((c) => c.account === l.account &&
        c.realm_folder === l.realm_folder && c.character_folder === l.character_folder);
      const first = String(l.character_folder).split("-")[0];
      // A `<Realm>/<First>` folder beside a `<First>-<Second>` one of the
      // same account: the first-name folder, which characters of that
      // first name may share.
      const shared = !String(l.character_folder).includes("-") && (read.firstNames || []).some((o) =>
        o.account === l.account && o.first_name === first);
      return { account: l.account, character: l.realm_folder + "/" + l.character_folder, first: first, shared: shared,
        state: !state ? "unlisted" : state.enabled === false ? "off" : state.enabled === true ? "on" : "unknown",
        word: state && typeof state.state === "string" ? state.state : "" };
    });
  }

  function addonButton(text, title, act) {
    const button = make("button", text);
    button.type = "button";
    button.className = "addons-do";
    if (title) button.title = title;
    button.disabled = addonsAct.busy;
    button.addEventListener("click", () => act(button));
    return button;
  }

  // A fix's button after an issue's line, or on a line of its own under
  // the issue's list.
  function addonFix(line, button) {
    const box = make("span");
    box.className = "patch-day-fix";
    box.appendChild(button);
    line.appendChild(box);
    return line;
  }

  function addonFixLine(button) {
    const line = make("p");
    line.className = "patch-day-fix-line";
    line.appendChild(button);
    return line;
  }

  // On or off for one character; off when no AddOns.txt was read.
  function addonStateButton(read, addon) {
    const who = addonCharacters(read, addon);
    const state = addonButton("On or off…", who.length
      ? "Turn " + visible(addon.name) + " off or on for one character"
      : "No character of this game has an AddOns.txt wowlab could read yet", (b) => openAddonState(b, read, addon));
    if (!who.length) {
      state.disabled = true;
      state.classList.add("addons-never");
    }
    return state;
  }

  // What a row can do: turn it off or on for a character, back it up and
  // restore it. The lab-addon is never in a profile, so it has no backup.
  function addonActions(read, addon, lab) {
    const box = make("span");
    box.className = "addons-actions";
    box.appendChild(addonStateButton(read, addon));
    if (!lab) {
      box.appendChild(addonButton("Update…", "Ask GitHub for " + visible(addon.name) +
        "'s latest releases, then install one through a plan", (b) => openAddonUpdate(b, read, addon)));
      box.appendChild(addonButton("Save a copy", "Keep a copy of " + visible(addon.name) +
        " and its saved settings in wowlab's own store", (b) => backUpAddon(b, read.flavor, addon)));
      box.appendChild(addonButton("Restore…", "Put back a copy of " + visible(addon.name) +
        " you kept", (b) => openRestore(b, read.flavor, addon)));
    }
    return box;
  }

  const ADDONS_COLUMNS = ["Name", "Version", "Source", "Status", "Size", "Last changed", "Actions"];

  function addonRow(read, listed, addon) {
    const tr = make("tr");
    tr.className = "addons-row";
    const name = make("th");
    name.scope = "row";
    const open = make("button", visible(addon.name));
    open.type = "button";
    open.className = "patch-day-open addons-name";
    open.title = "Show " + visible(read.flavor + "/" + addon.path) + " in the Explorer";
    open.addEventListener("click", () => patchDayOpen(read.flavor + "/" + addon.path));
    name.appendChild(open);
    const title = addonTitleOf(addon);
    if (title) name.appendChild(make("small", visible(title)));
    tr.appendChild(name);
    const version = addonVersion(addon);
    tr.appendChild(make("td", version === null ? "" : visible(version)));
    tr.appendChild(make("td", addonSource(listed, addon.name)));
    const status = make("td");
    status.className = "addons-status";
    status.append(...addonChips(read, addon).map(addonChip));
    const flags = addonScanDetail(read, addon);
    if (flags) status.appendChild(flags);
    tr.appendChild(status);
    const size = addonSizeOf(listed, addon.name);
    const sizeCell = make("td", size && hubNum(size.bytes) !== null ? addonSize(size.bytes) + (size.complete === false ? " or more" : "")
      : size ? "not read" : "");
    if (size && hubNum(size.bytes) === null) sizeCell.title = "wowlab stopped at its limit of entries before this folder";
    if (size && hubNum(size.bytes) !== null) {
      sizeCell.title = pluralWord(size.bytes, " byte") + " in " + pluralWord(hubNum(size.files) || 0, " file") +
        (size.complete === false ? "; wowlab could not look at all of it" : "");
    }
    tr.appendChild(sizeCell);
    const changed = size && hubNum(size.changed_ns) !== null ? localTime(size.changed_ns) : "";
    const when = make("td", changed.split(" ")[0]);
    if (changed) when.title = "Newest file time on disk: " + changed;
    tr.appendChild(when);
    const lab = Boolean(listed) && listed.folders.some((f) => f.folder === addon.name && f.lab_addon === true);
    const actions = make("td");
    actions.appendChild(addonActions(read, addon, lab || patchDayFold(addon.name) === "wowlab"));
    tr.appendChild(actions);
    return tr;
  }

  function addonsBlock(read, several) {
    const item = make("div");
    item.className = "addons-block";
    if (several) item.appendChild(make("h4", visible(read.flavor)));
    if (read.addons === null) {
      const said = make("p", read.checkError || "wowlab could not check the addons.");
      said.className = "patch-day-error";
      item.appendChild(said);
      return item;
    }
    const listed = addonsSourcesOf(read.flavor);
    const all = make("p");
    all.className = "addons-all";
    all.appendChild(addonButton("Save a copy of all addons", "Keep a copy of every addon and its saved settings in wowlab's own store",
      (b) => backUpAll(b, read.flavor)));
    all.appendChild(addonButton("Restore all addons…", "Put back a copy of every addon you kept",
      (b) => openRestore(b, read.flavor, null)));
    if (read.addons.length) {
      const scan = addonButton("Scan the addons", "Read every addon's Lua and TOC files, without running them, " +
        "and flag what is worth a look, with its file and line. It can take a minute.",
        (b) => scanAddons(b, read.flavor, several));
      const held = addonScans.get(read.flavor);
      if (held && held.busy) scan.disabled = true;
      all.appendChild(scan);
    }
    all.appendChild(addonButton("Update all…", "Ask GitHub for every addon's latest release, then update " +
      "the ones that differ through a plan", (b) => openUpdateAll(b, read.flavor)));
    item.appendChild(all);
    if (!read.addons.length) {
      item.appendChild(make("p", "No addons are installed."));
      return item;
    }
    const scroll = make("div");
    scroll.className = "addons-scroll";
    const table = make("table");
    table.className = "char-table addons-table";
    const caption = make("caption", "Addons in " + visible(read.flavor));
    caption.className = "unseen";
    table.appendChild(caption);
    const head = make("thead");
    const tr = make("tr");
    for (const label of ADDONS_COLUMNS) {
      const th = make("th", label);
      th.scope = "col";
      if (label === "Last changed") th.title = "The newest file time on disk";
      tr.appendChild(th);
    }
    head.appendChild(tr);
    table.appendChild(head);
    const body = make("tbody");
    for (const addon of read.addons) body.appendChild(addonRow(read, listed, addon));
    table.appendChild(body);
    scroll.appendChild(table);
    item.appendChild(scroll);
    return item;
  }

  // Every flavor read; drawn again when the sources read comes in.
  function drawAddonsTable() {
    const several = patchDay.flavors.length > 1;
    byId("addons-tables").replaceChildren(...patchDay.flavors.map((r) => addonsBlock(r, several)));
  }

  // The panel under the table: one fix, backup or restore at a time.

  function clearAddonsPlan() {
    addonsAct.pending = null;
    byId("addons-act-confirm-box").hidden = true;
    byId("addons-act-plan-lines").textContent = "";
    byId("addons-act-plan-lines").hidden = true;
    byId("addons-act-note").textContent = "";
    const confirm = byId("addons-act-confirm");
    confirm.hidden = true;
    confirm.disabled = true;
    confirm.textContent = "Confirm";
    const said = byId("addons-act-said");
    said.textContent = "";
    said.hidden = true;
  }

  // The panel, opened for one thing: its heading and words, and a pick
  // when there is a choice to make.
  function openAddonsAct(opener, kind, flavor, addon, heading, words) {
    if (addonsAct.busy) return false;
    ++addonsAct.seq;
    addonsAct.kind = kind;
    addonsAct.flavor = flavor;
    addonsAct.addon = addon;
    addonsAct.choices = [];
    addonsAct.opener = opener || null;
    clearAddonsPlan();
    addonsActSay("", false);
    byId("addons-act").hidden = false;
    byId("addons-act-heading").textContent = heading;
    byId("addons-act-words").textContent = words;
    byId("addons-act-pick-box").hidden = true;
    byId("addons-act-pick").replaceChildren();
    byId("addons-act-plan").hidden = true;
    byId("addons-act-link-box").hidden = true;
    byId("addons-act-link").hidden = true;
    byId("addons-act-link").textContent = "";
    byId("addons-act-heading").focus();
    return true;
  }

  function offerAddonsChoices(label, choices) {
    addonsAct.choices = choices;
    const pick = byId("addons-act-pick");
    const nodes = [];
    let group = null;
    choices.forEach((c, at) => {
      const option = make("option", c.label);
      option.value = String(at);
      if (typeof c.group !== "string") {
        nodes.push(option);
        return;
      }
      if (group === null || group.label !== visible(c.group)) {
        group = make("optgroup");
        group.label = visible(c.group);
        nodes.push(group);
      }
      group.appendChild(option);
    });
    pick.replaceChildren(...nodes);
    byId("addons-act-pick-label").textContent = label;
    byId("addons-act-pick-box").hidden = choices.length === 0;
    byId("addons-act-plan").hidden = choices.length === 0;
  }

  function closeAddonsAct() {
    if (addonsAct.busy) return;
    ++addonsAct.seq;
    addonsAct.pending = null;
    byId("addons-act").hidden = true;
    const opener = addonsAct.opener;
    addonsAct.opener = null;
    if (opener && typeof opener.focus === "function") opener.focus();
  }

  // The plan run of one change; Confirm is offered only when the server
  // minted a token for it, with the server's plan lines, note and label.
  async function planAddons(command, params) {
    const seq = ++addonsAct.seq;
    clearAddonsPlan();
    addonsActSay("Working out what would change…", false);
    const reply = await postRun({ command: command, params: params });
    if (seq !== addonsAct.seq) return;
    if (reply.error) {
      addonsActSay(reply.error, true);
      return;
    }
    const result = reply.result;
    const outcome = result.outcome && typeof result.outcome.text === "string" ? result.outcome : null;
    const offer = result.confirm && result.confirm.stage === "plan" ? result.confirm : null;
    const token = offer && typeof offer.token === "string" && offer.token ? offer.token : null;
    if (!token) {
      let nothing = false;
      try {
        const report = JSON.parse(result.stdout);
        nothing = result.exit_code === 0 && Boolean(report) && report.written === false;
      } catch (_) {
        // no report: the command's own words say why
      }
      if (addonRunning(result)) addonsActSay(ADDON_RUNNING, true);
      else addonsActSay(nothing ? "Nothing would change: it is already so." : outcome ? outcome.text : "", !nothing);
      const text = String(result.stderr || "").trim();
      const said = byId("addons-act-said");
      said.textContent = nothing ? "" : shown(text);
      said.hidden = nothing || !text;
      return;
    }
    const lines = Array.isArray(offer.plan_lines) ? offer.plan_lines.filter((l) => typeof l === "string") : [];
    let report = null;
    try {
      report = JSON.parse(result.stdout);
    } catch (_) {
      // no report: the plan lines and the note say what it does
    }
    if (addonsPlanEmpty(report)) {
      // The plan's own report holds nothing to change: no Confirm.
      addonsActSay("Nothing would change.", false);
      return;
    }
    if (addonsAct.kind === "orphans" && lines.some((l) => /\.lua\.bak\b/.test(l))) {
      byId("addons-act-words").textContent += " The game's backup copies (.lua.bak) listed here are removed too.";
    }
    addonsAct.pending = { command: command, params: params, token: token };
    addonsActSay(outcome ? outcome.text : "", false);
    const planLines = byId("addons-act-plan-lines");
    // The server leaves the lines out of a plan too long for its output
    // limit, and still sends the token and the note: say so, with the
    // command, and keep Confirm.
    planLines.textContent = lines.length ? lines.map(shown).join("\n")
      : "The plan is too long to show here. To read it whole first, run this in a terminal: " +
        addonsCommandText(command, params) + " (it shows the plan and asks before it changes anything).";
    planLines.hidden = false;
    byId("addons-act-confirm-box").hidden = false;
    byId("addons-act-note").textContent = typeof offer.note === "string" ? shown(offer.note) : "";
    const confirm = byId("addons-act-confirm");
    if (typeof offer.label === "string" && offer.label) confirm.textContent = offer.label;
    confirm.hidden = false;
    confirm.disabled = false;
    byId("addons-act-plan-heading").focus();
  }

  // A value as a terminal takes it: bare when it is plain, else in single
  // quotes, an embedded `'` written as `'\''` (realm folders hold spaces;
  // inside double quotes an interactive shell would still expand `!`).
  function addonsQuote(value) {
    const text = String(value);
    if (/^[A-Za-z0-9_.,:\/=+@%][A-Za-z0-9_.,:\/=+@%#-]*$/.test(text)) return text;
    return "'" + text.split("'").join("'\\''") + "'";
  }

  // The whole command a plan ran, as the player would type it: the command
  // words, its arguments in the order the command declares them, then every
  // option in the order the page gave it, by the option text the server
  // sent. Shown as text, never run.
  function addonsCommandText(command, params) {
    const offered = offeredCommands.find((c) => c && samePath(c.path, command));
    const declared = offered && Array.isArray(offered.params) ? offered.params : [];
    const words = ["wowlab", ...command];
    for (const p of declared) {
      if (p && p.kind === "argument" && params[p.name] !== undefined) {
        for (const v of [].concat(params[p.name])) words.push(addonsQuote(v));
      }
    }
    for (const name of Object.keys(params)) {
      const p = declared.find((d) => d && d.name === name);
      if (p && p.kind === "argument") continue;
      const label = p && typeof p.label === "string" && p.label ? p.label : "--" + name.replace(/_/g, "-");
      const value = params[name];
      if (value === true) words.push(label);
      else if (value === false || value === null || value === undefined) continue;
      else for (const v of [].concat(value)) words.push(label, addonsQuote(v));
    }
    return visible(words.join(" "));
  }

  // Whether a plan's report holds nothing to change: its writes and
  // deletes (`plan`), its line changes (`changes`) or its files (`files`)
  // are there and every one of them is empty. A report with none of them
  // is not taken as empty.
  function addonsPlanEmpty(report) {
    if (!report || typeof report !== "object" || Array.isArray(report)) return false;
    const lists = ["plan", "changes", "files"].filter((key) => Array.isArray(report[key]));
    return lists.length > 0 && lists.every((key) => report[key].length === 0);
  }

  // The confirmed run of the plan shown: its command and parameters as the
  // plan ran them, and the server's token; one click, one run. The addons
  // are read again after it, whatever it did.
  async function confirmAddons() {
    const plan = addonsAct.pending;
    if (plan === null || addonsAct.busy) return;
    addonsAct.pending = null;
    const seq = ++addonsAct.seq;
    const confirm = byId("addons-act-confirm");
    confirm.disabled = true;
    confirm.hidden = true;
    addonsBusy(true);
    addonsActSay("Writing…", false);
    const reply = await postRun({ command: plan.command, params: plan.params, confirm: plan.token });
    addonsBusy(false);
    // The store and the install may have changed: the backup line reads again.
    backup.stale = true;
    if (seq !== addonsAct.seq) return;
    if (reply.error) {
      addonsActSay(reply.error, true);
      return;
    }
    const result = reply.result;
    const outcome = result.outcome && typeof result.outcome.text === "string" ? result.outcome : null;
    const note = result.confirm && typeof result.confirm.note === "string" ? result.confirm.note : "";
    if (addonRunning(result)) addonsActSay(ADDON_RUNNING, true);
    else addonsActSay(outcome ? outcome.text : "", Boolean(outcome && outcome.alert));
    byId("addons-act-note").textContent = shown(note);
    byId("addons-act-confirm-box").hidden = !note;
    byId("addons-act-plan-lines").hidden = true;
    const text = result.exit_code !== 0 ? String(result.stderr || "").trim() : "";
    const said = byId("addons-act-said");
    said.textContent = shown(text);
    said.hidden = !text;
    byId("addons-act-status").focus();
    if (result.exit_code === 0) {
      // A restore, an install or an update may change an addon's files: the scans are dropped.
      if (plan.command === ADDONS_APPLY || plan.command === ADDONS_INSTALL || plan.command === ADDONS_UPDATE) dropAddonScans();
      readAddonsAgain();
    }
  }

  // While a confirmed run or a backup is in flight, nothing else starts:
  // the table's buttons and the panel's wait for it.
  function addonsBusy(on) {
    addonsAct.busy = on;
    byId("addons-act-plan").disabled = on;
    byId("addons-act-close").disabled = on;
    byId("addons-act-pick").disabled = on;
    for (const box of ["addons-tables", "patch-day-lines"]) {
      for (const button of byId(box).querySelectorAll(".addons-do")) {
        button.disabled = on || button.classList.contains("addons-never");
      }
    }
  }

  // After a change: the hub's report, the checks and the sources again.
  function readAddonsAgain() {
    hub.asked = null;
    sources.asked = null;
    if (tabShown === "addons") showTab("addons");
  }

  function addonsPlanPicked() {
    const choice = addonsAct.choices[Number(byId("addons-act-pick").value)];
    if (!choice || addonsAct.busy) return;
    if (choice.pin) pinAddon(choice.params);
    else planAddons(choice.command, choice.params);
  }

  // Update one addon (M25-25): GitHub is asked for its releases when the
  // player presses Update…, never before; each zip of the latest release
  // (and of a newer pre-release) is a choice whose plan is `addons
  // install`, fetched then and shown before Confirm. Pinning it, or not, is
  // a choice too.
  async function openAddonUpdate(opener, read, addon) {
    if (!openAddonsAct(opener, "update", read.flavor, addon.name, "Update " + visible(addon.name),
      "wowlab asks GitHub for its latest releases now, and only now. Pick one: the plan shows the version " +
      "change, the folders and every file it adds, replaces or deletes before anything changes. The game must " +
      "be closed, and wowlab undo puts the old files back; saved settings are not touched.")) return;
    const seq = addonsAct.seq;
    addonsActSay("Asking GitHub…", false);
    const asked = await runJson(ADDONS_UPDATES, { flavor: read.flavor, folders: [addon.name] }, false, true);
    if (seq !== addonsAct.seq) return;
    const checks = asked.data && Array.isArray(asked.data.checks) ? objects(asked.data.checks) : null;
    if (checks === null) {
      addonsActSay(asked.error ? shown(asked.error) : ADDONS_SAID, true);
      return;
    }
    const check = checks[0] || null;
    const choices = [];
    const releases = check ? [check.latest, check.newer_prerelease].filter((r) => r && typeof r === "object") : [];
    for (const release of releases) {
      if (!hubStr(release.tag)) continue;
      for (const asset of objects(release.assets)) {
        if (!hubStr(asset.name) || !/\.zip$/i.test(asset.name) || !hubStr(asset.download_url)) continue;
        choices.push({
          label: "Install " + visible(release.tag) + (release.prerelease === true ? " (a pre-release)" : "") +
            ": " + visible(asset.name),
          command: ADDONS_INSTALL,
          params: { flavor: read.flavor, addon: addon.name, tag: release.tag, asset: asset.name },
        });
      }
    }
    choices.push({ label: "Pin it at its version, so Update all leaves it alone", pin: true,
      params: { flavor: read.flavor, addon: addon.name } });
    choices.push({ label: "Unpin it", pin: true, params: { flavor: read.flavor, addon: addon.name, off: true } });
    addonsActSay(addonUpdateWords(check), false);
    offerAddonsChoices("What to do", choices);
  }

  function addonUpdateWords(check) {
    if (!check) return "GitHub was not asked.";
    const installed = texts(check.installed).map(visible).join(", ") || "no version";
    const latest = check.latest && hubStr(check.latest.tag) ? visible(check.latest.tag) : null;
    const said = Object.prototype.hasOwnProperty.call(ADDON_UPDATE_STATES, check.state)
      ? ADDON_UPDATE_STATES[check.state] : visible(String(check.state));
    return "Installed: " + installed + "." + (latest ? " Latest release: " + latest + "." : "") + " " + said + ".";
  }

  // A pin changes only wowlab's own data: it runs at once, with no plan.
  async function pinAddon(params) {
    const seq = ++addonsAct.seq;
    clearAddonsPlan();
    const done = await runJson(ADDONS_PIN, params, false, true);
    if (seq !== addonsAct.seq) return;
    if (done.error) {
      addonsActSay(shown(done.error), true);
      return;
    }
    addonsActSay(done.data && done.data.pinned === true ? "Pinned: Update all leaves it alone."
      : "Not pinned: Update all may update it.", false);
  }

  // Update all (M25-25): one plan, `addons update --all`, which asks GitHub
  // when it runs and leaves pinned addons, ones changed since wowlab
  // installed them, and ones wowlab did not install (by hand or another
  // app), alone, each with a line in the plan.
  function openUpdateAll(opener, flavor) {
    if (!openAddonsAct(opener, "updateAll", flavor, null, "Update all addons",
      "wowlab asks GitHub for the latest release of every addon whose repository it knows, now and only now, " +
      "and plans to install each one whose version differs from the installed one (wowlab does not compare " +
      "versions, so it may be older). Pinned addons, ones changed since wowlab installed them, and ones wowlab " +
      "did not install (by hand or another app) are left alone, each with a line in the plan: to update one of " +
      "those, use its row's Update…. The game must be closed, and wowlab undo puts every old file back.")) return;
    offerAddonsChoices("Which", [{ label: "Every addon whose latest GitHub release differs from the installed version", command: ADDONS_UPDATE,
      params: { flavor: flavor, all_folders: true } }]);
  }

  // The fixes, each opening the panel.

  // On or off for one character: the characters whose AddOns.txt wowlab
  // read, grouped by first name, each with the change it would make: off
  // when the file says on, on when it says off, and both when it does not
  // list the addon (it is then at the game's default) or says something else.
  function openAddonState(opener, read, addon) {
    const who = addonCharacters(read, addon);
    if (!openAddonsAct(opener, "state", read.flavor, addon.name, "Turn " + visible(addon.name) + " off or on",
      "For one character. The game must be closed. Some characters have two AddOns.txt files; wowlab changes " +
      "only the one you pick, and which one the game reads is not yet confirmed.")) return;
    const choices = [];
    const firsts = [...new Set(who.map((c) => c.first))].sort();
    for (const first of firsts) {
      for (const c of who.filter((w) => w.first === first)) {
        const name = visible(c.character) + (c.shared ? " (first-name folder; may be shared by characters of this first name)" : "");
        const why = c.state === "unlisted" ? " (not listed: at the game's default)"
          : c.state === "unknown" ? " (the file says '" + visible(c.word) + "')" : "";
        const params = { addon: addon.name, character: c.character, account: c.account, flavor: read.flavor };
        if (c.state !== "off") choices.push({ group: first, label: "Turn off for " + name + why, command: ADDONS_DISABLE, params: params });
        if (c.state !== "on") choices.push({ group: first, label: "Turn on for " + name + why, command: ADDONS_ENABLE, params: params });
      }
    }
    offerAddonsChoices("Character", choices);
  }

  // Saved data no installed addon declares: one addon's, or all of them.
  function openOrphans(opener, flavor, addon) {
    const heading = addon === null ? "Remove saved data no addon declares" : "Remove " + visible(addon) + "'s saved data";
    if (!openAddonsAct(opener, "orphans", flavor, addon, heading,
      "If an addon of this name declares this saved data again (installed again, or a version that saves it), " +
      "it reads it again; removing it loses those settings.")) return;
    const params = { flavor: flavor };
    if (addon !== null) params.addon = addon;
    planAddons(ADDONS_ORPHANS, params);
  }

  // The game's "Load out of date AddOns" box, ticked.
  function openOutOfDate(opener, flavor) {
    if (!openAddonsAct(opener, "cvar", flavor, null, "Load out of date addons",
      "Sets checkAddonVersion to 0 in Config.wtf. In the retail game this is the AddOns list's 'Load out of date " +
      "AddOns' box; that this game uses the same setting is not yet confirmed. It loads addons whose TOC lists an " +
      "older interface; an addon loaded this way may still fail.")) return;
    planAddons(ADDONS_CVAR, Object.assign({ flavor: flavor }, ADDONS_OUT_OF_DATE));
  }

  // A missing dependency: the page of the addon that needs it, when an
  // addon app recorded one on a site the page links to.
  function openAddonPage(opener, flavor, addon, missing, unloadable) {
    const needs = [...missing, ...unloadable];
    const words = [];
    if (missing.length) {
      words.push(visible(addon) + " needs " + missing.map(visible).join(", ") + ", which " +
        (missing.length === 1 ? "is" : "are") + " not installed. wowlab cannot install it yet.");
    }
    for (const name of unloadable) {
      words.push(visible(name) + " is installed but has no TOC this game loads; reinstall a version made for this game.");
    }
    if (!openAddonsAct(opener, "page", flavor, addon, "What " + visible(addon) + " needs", words.join(" "))) return;
    const listed = addonsSourcesOf(flavor);
    for (const record of addonRecords(listed, addon)) {
      for (const [site, siteName] of ADDON_PAGE_SITES) {
        const checked = outsideAddress(record.external_url, site);
        if (checked === null) continue;
        const link = byId("addons-act-link");
        pointLink(link, checked);
        link.textContent = "Open " + visible(addon) + "'s page on " + siteName;
        link.title = visible(addon) + "'s page on " + siteName + ", which may say what it needs";
        link.hidden = false;
        byId("addons-act-link-box").hidden = false;
        return;
      }
    }
    addonsActSay(listed === null
      ? "wowlab has not read where your addons came from yet, so it has no page to link to."
      : "wowlab knows no page for " + visible(addon) + ": no addon app it reads recorded one. " +
        "Look for " + needs.map(visible).join(", ") + " where you get your addons.", false);
  }

  // The time a backup's name carries, local: YYYYMMDD-HHMMSS.
  function addonsStamp() {
    const now = new Date();
    const two = (n) => String(n).padStart(2, "0");
    return now.getFullYear() + two(now.getMonth() + 1) + two(now.getDate()) + "-" +
      two(now.getHours()) + two(now.getMinutes()) + two(now.getSeconds());
  }

  // A folder name as a profile name may hold it.
  const addonsSlug = (name) => String(name).replace(/[^A-Za-z0-9._-]/g, "_").slice(0, 40);

  async function runBackup(flavor, params, what) {
    addonsBusy(true);
    try {
      const made = await runJson(ADDONS_SAVE, Object.assign({ flavor: flavor }, params), false, true);
      const report = made.data;
      const profile = report && typeof report === "object" && report.profile && typeof report.profile === "object"
        ? report.profile : null;
      if (!profile || !hubStr(profile.name)) {
        addonsActSay(made.error ? shown(made.error) : ADDONS_SAID, true);
        return;
      }
      const files = hubNum(profile.files);
      addonsActSay("Kept " + what + " as " + visible(profile.name) +
        (files === null ? "" : ", " + pluralWord(files, " file")) + ", in wowlab's own store. Restore puts it back.", false);
    } finally {
      addonsBusy(false);
    }
  }

  // One addon: its folder and every saved-data file `sv list` finds for it
  // (account-wide and per character; never the game's backup copies).
  async function backUpAddon(opener, flavor, addon) {
    if (!openAddonsAct(opener, "backup", flavor, addon.name, "Save a copy of " + visible(addon.name),
      "Keeps its folder and the saved-data files wowlab lists for it, account-wide and per character, in wowlab's " +
      "own store. Whether it is on or off for each character is kept only by Save a copy of all addons. " +
      "Nothing in your game folder changes.")) return;
    const seq = addonsAct.seq;
    addonsActSay("Finding its saved settings…", false);
    const listed = await runJson(ADDONS_SV_LIST, { flavor: flavor }, false, true);
    if (seq !== addonsAct.seq) return;
    const files = listed.data && Array.isArray(listed.data.files) ? objects(listed.data.files) : null;
    if (files === null) {
      addonsActSay(listed.error ? shown(listed.error) : ADDONS_SAID, true);
      return;
    }
    const subtree = [addon.path, ...files.filter((f) => f.blizzard !== true && f.backup !== true &&
      typeof f.addon === "string" && patchDayFold(f.addon) === patchDayFold(addon.name) &&
      typeof f.path === "string" && f.path !== "").map((f) => f.path)];
    addonsActSay("Backing up " + visible(addon.name) + "…", false);
    await runBackup(flavor, { name: ADDONS_ONE + addonsSlug(addon.name) + "-" + addonsStamp(), subtree: subtree },
      visible(addon.name));
  }

  async function backUpAll(opener, flavor) {
    if (!openAddonsAct(opener, "backup", flavor, null, "Save a copy of all addons",
      "Keeps every addon, which ones are on for each character, and their saved settings in wowlab's own store. " +
      "Nothing in your game folder changes.")) return;
    addonsActSay("Backing up every addon…", false);
    await runBackup(flavor, { name: ADDONS_ALL + addonsStamp(), preset: [ADDONS_PRESET] }, "every addon");
  }

  // Restore: the backups of this addon (or of all of them) kept from this
  // game folder, newest first, to pick from; then `profile apply`'s plan.
  async function openRestore(opener, flavor, addon) {
    const one = addon !== null;
    const heading = one ? "Restore " + visible(addon.name) : "Restore all addons";
    if (!openAddonsAct(opener, "restore", flavor, one ? addon.name : null, heading,
      (one ? "Puts its folder and its saved settings back as they were in the backup, "
        : "Puts every addon and its saved settings back as they were in the backup, ") +
      "and removes files added there since. The game must be closed.")) return;
    const seq = addonsAct.seq;
    addonsActSay("Reading your backups…", false);
    const listed = await runJson(ADDONS_PROFILES, {}, false, true);
    if (seq !== addonsAct.seq) return;
    const all = listed.data && Array.isArray(listed.data.profiles) ? objects(listed.data.profiles) : null;
    if (all === null) {
      addonsActSay(listed.error ? shown(listed.error) : ADDONS_SAID, true);
      return;
    }
    // One addon's: exactly `addon-<its slug>-<YYYYMMDD>-<HHMMSS>`, so another
    // folder whose name starts the same is never among them.
    const stem = one ? ADDONS_ONE + addonsSlug(addon.name) + "-" : "";
    const exact = (name) => name.length === stem.length + 15 && name.startsWith(stem) &&
      /^\d{8}-\d{6}$/.test(name.slice(stem.length));
    let kept = all.filter((p) => typeof p.name === "string" && p.flavor_folder === flavor &&
      (one ? exact(p.name) : texts(p.presets).includes(ADDONS_PRESET)))
      .sort((a, b) => (String(b.created_at) < String(a.created_at) ? -1 : String(b.created_at) > String(a.created_at) ? 1 : 0));
    if (one) {
      // The name may be another folder's of the same spelling: the backup
      // must hold this folder.
      const want = (flavor + "/" + addon.path).toLowerCase();
      const held = [];
      for (const p of kept.slice(0, ADDONS_RESTORE_MAX)) {
        const shownProfile = await runJson(ADDONS_PROFILE, { name: p.name }, false, true);
        if (seq !== addonsAct.seq) return;
        const subtrees = shownProfile.data ? texts(shownProfile.data.subtrees) : [];
        if (subtrees.some((s) => s.toLowerCase() === want)) held.push(p);
      }
      kept = held;
    }
    if (!kept.length) {
      addonsActSay(one ? "You have no backup of " + visible(addon.name) + " from this game folder: Save a copy keeps one."
        : "You have no backup of all addons from this game folder: Save a copy of all addons keeps one.", false);
      return;
    }
    addonsActSay("", false);
    offerAddonsChoices("Backup", kept.map((p) => ({
      label: visible(p.name) + (hubStr(p.created_at) ? ", taken " + (backupAgeWords(p.created_at) || visible(p.created_at)) : ""),
      command: ADDONS_APPLY,
      params: { name: p.name },
    })));
  }

  byId("addons-act-plan").addEventListener("click", addonsPlanPicked);
  byId("addons-act-confirm").addEventListener("click", () => confirmAddons());
  byId("addons-act-close").addEventListener("click", closeAddonsAct);

  // ─── crash reports (M25-42) ───
  // Per flavor the hub's report lists, the `crashes` of `addons crashes
  // --json`: each report the game left in Errors/, newest first, with the
  // time in its name, what stopped the game and its process number. The
  // reports read so far name no addon, so nothing here ties a crash to an
  // addon. Read the first time the Addons view is shown, after where each
  // addon came from, one run at a time. Nothing here edits anything.

  const crashes = {
    asked: null, // the reads, once; asked again after the hub failed
    flavors: [], // per flavor folder, what `addons crashes` said
  };

  const CRASH_STATES = {
    too_large: "too large to read",
    not_read: "not read",
    not_text: "not text wowlab can read",
    link: "a link, which wowlab does not follow",
    not_a_file: "not a file",
    unreadable: "could not be read",
  };

  function crashesSay(text, isError) {
    const node = byId("crashes-status");
    announce(node, text, Boolean(isError));
    node.classList.toggle("error", Boolean(isError));
  }

  function loadCrashes() {
    if (!crashes.asked) {
      crashes.asked = (async () => {
        await loadHub();
        if (!hub.report) {
          crashes.asked = null;
          return;
        }
        await (sources.asked || Promise.resolve()).then(undefined, () => undefined);
        const folders = [...new Set(hub.report.flavors || [])];
        if (!folders.length) {
          crashesSay("wowlab found no flavor folder to read.", false);
          return;
        }
        crashesSay("Reading the game's crash reports…", false);
        const read = [];
        for (const folder of folders) {
          const reply = await runJson(["addons", "crashes"], { flavor: folder }, false, true);
          read.push(crashesRead(folder, reply));
        }
        crashes.flavors = read;
        crashesSay("", false);
        drawCrashes();
      })();
    }
    return crashes.asked;
  }

  function crashesRead(folder, reply) {
    const data = reply.data && typeof reply.data === "object" ? reply.data.crashes : null;
    if (!data || typeof data !== "object" || !Array.isArray(data.reports)) {
      return {
        flavor: folder,
        error: reply.error ? shown(reply.error) : "wowlab addons crashes printed something this page does not know.",
        state: "", detail: "", reports: [], leftOut: 0, notRead: 0,
      };
    }
    return {
      flavor: folder,
      error: "",
      state: hubStr(data.folder_state) || "",
      detail: hubStr(data.folder_detail) || "",
      reports: objects(data.reports).filter((r) => typeof r.file === "string"),
      leftOut: hubNum(data.left_out) || 0,
      notRead: hubNum(data.not_read) || 0,
    };
  }

  function crashesLine(box, className, text) {
    const line = make("p", text);
    line.className = className;
    box.appendChild(line);
  }

  // One report: when, what stopped the game, the process; its file name below.
  function crashItem(report) {
    const item = make("li");
    item.className = "crashes-item";
    const when = hubStr(report.time) ? report.time.replace("T", " ") : "no date in its name";
    item.appendChild(make("strong", when));
    const text = report.text && typeof report.text === "object" ? report.text : null;
    let what;
    if (text) {
      const pid = hubNum(text.process_id) !== null ? text.process_id : hubNum(report.name_process_id);
      const odd = hubNum(text.unclassified) || 0;
      const past = hubNum(text.tail_lines) || 0;
      what = (hubStr(text.exception) ? visible(text.exception) : "no Exception line") +
        (pid === null ? "" : ", process " + pid) +
        (odd ? ", " + grouped(odd) + " line" + (odd === 1 ? "" : "s") + " wowlab does not recognise" : "") +
        (past ? ", " + grouped(past) + " more line" + (past === 1 ? "" : "s") + " past wowlab's limit, not read" : "");
    } else {
      what = CRASH_STATES[report.state] || "not read";
      if (hubStr(report.detail)) what += " (" + visible(report.detail) + ")";
    }
    item.appendChild(make("span", " " + what));
    crashesLine(item, "crashes-file", visible(report.file));
    return item;
  }

  function crashesBlock(read, several) {
    const item = make("li");
    if (several) item.appendChild(make("h4", visible(read.flavor)));
    if (read.error) {
      crashesLine(item, "crashes-error", read.error);
      return item;
    }
    if (read.state === "missing") {
      crashesLine(item, "crashes-clear", "No Errors folder. A crash may not always leave a report here.");
      return item;
    }
    if (read.state !== "read") {
      crashesLine(item, "crashes-error", "wowlab could not read the Errors folder" +
        (read.detail ? ": " + visible(read.detail) : "") + ".");
      return item;
    }
    if (!read.reports.length) {
      crashesLine(item, "crashes-clear", "No reports in Errors/. A crash may not always leave one here.");
      return item;
    }
    const list = make("ul");
    list.className = "crashes-list";
    list.replaceChildren(...read.reports.map(crashItem));
    item.appendChild(list);
    if (read.notRead) crashesLine(item, "crashes-clear", grouped(read.notRead) + " not read: wowlab's limit on what it reads from this folder was reached");
    if (read.leftOut) crashesLine(item, "crashes-clear", "and " + grouped(read.leftOut) + " older, not read");
    return item;
  }

  function drawCrashes() {
    const several = crashes.flavors.length > 1;
    byId("crashes-lines").replaceChildren(...crashes.flavors.map((r) => crashesBlock(r, several)));
  }

  // ─── where each addon came from (M22-16) ───
  // Per flavor the hub's report lists, the `sources` of `addons list
  // --json`: the records of the addon managers wowlab reads (the WowUp
  // app's and, since M22-25, the CurseForge app's), joined to the addon
  // folders of their own game folder by the command. Every judgement
  // (which game folder an app manages, a record that no longer matches, an update, a
  // folder in no list or in both) is the command's;
  // the page lays it out. Read the first time the Addons view is shown,
  // after the patch-day reads, one run at a time. Nothing here edits
  // anything, and no address in a record becomes a link.

  const sources = {
    asked: null, // the reads, once; asked again after the hub failed
    flavors: [], // per flavor folder, what `addons list` said
  };

  function sourcesSay(text, isError) {
    const node = byId("sources-status");
    announce(node, text, Boolean(isError));
    node.classList.toggle("error", Boolean(isError));
  }

  function loadSources() {
    if (!sources.asked) {
      sources.asked = (async () => {
        await loadHub();
        if (!hub.report) {
          // The hub's own line says why; the next visit asks again.
          sources.asked = null;
          return;
        }
        await (patchDay.reading || Promise.resolve());
        const folders = [...new Set(hub.report.flavors || [])];
        if (!folders.length) {
          sourcesSay("wowlab found no flavor folder to read.", false);
          return;
        }
        sourcesSay("Reading where your addons came from…", false);
        const read = [];
        for (const folder of folders) {
          const reply = await runJson(["addons", "list"], { flavor: folder }, false, true);
          read.push(sourcesRead(folder, reply));
        }
        sources.flavors = read;
        sourcesSay("", false);
        drawSources();
      })();
    }
    return sources.asked;
  }

  function sourcesRead(folder, reply) {
    const data = reply.data && typeof reply.data === "object" ? reply.data.sources : null;
    if (!data || typeof data !== "object" || !Array.isArray(data.files) || !Array.isArray(data.records) ||
        !Array.isArray(data.folders) || !Array.isArray(data.scopes)) {
      return {
        flavor: folder,
        error: reply.error ? shown(reply.error) : "wowlab addons list printed something this page does not know.",
        files: [], scopes: [], records: [], folders: [],
      };
    }
    return {
      flavor: folder,
      error: "",
      files: data.files.map((f) => (f && typeof f === "object" ? f : {})),
      // One per file, in file order: never filtered, so the two stay paired.
      scopes: data.scopes.map((s) => (s && typeof s === "object" ? s : {})),
      records: objects(data.records).filter((r) => typeof r.record_id === "string"),
      folders: objects(data.folders).filter((f) => typeof f.folder === "string"),
      judgedBy: texts(data.judged_by),
      // What each folder holds on disk, for the addons table (M25-21).
      sizes: objects(reply.data.sizes).filter((s) => typeof s.folder === "string"),
    };
  }

  // The app a record or a list is from, as the command names it.
  function sourcesApp(item) {
    return hubStr(item.manager) ? visible(item.manager) : "the app";
  }

  // "WowUp's list", or "WowUp's or CurseForge's list".
  function sourcesLists(apps) {
    return apps.map((a) => visible(a) + "'s").join(" or ") + " list";
  }

  function sourcesLine(box, className, text) {
    const line = make("p", text);
    line.className = className;
    box.appendChild(line);
  }

  // `n` and a word, the word made plural with an s.
  function sourcesCount(n, word) {
    return n === null ? "?" + word + "s" : grouped(n) + word + (n === 1 ? "" : "s");
  }

  // The present folders' versions, each with the folders that carry it.
  function sourcesVersions(versions) {
    const all = objects(versions).filter((v) => typeof v.version === "string");
    if (all.length === 1 && texts(all[0].folders).length === 1) return "the TOC here says " + visible(all[0].version);
    return "the TOCs here say " + all.map((v) => {
      const folders = texts(v.folders);
      const more = folders.length - 1;
      return visible(v.version) + " (" + visible(folders[0] || "") + (more > 0 ? " and " + more + " more" : "") + ")";
    }).join(", ");
  }

  // A version as said: CurseForge's is the name of a file, and one with
  // no version in it is not compared.
  function sourcesVersion(record, version) {
    if (record.version_is_file_name !== true) return visible(version);
    if (record.version_in_name === false && version === record.installed_version) {
      return "file " + visible(version) + " names no version; not compared";
    }
    return "file " + visible(version);
  }

  // One record as a line: its name, the site, the version its app
  // installed, and the update the app knew of, that the app marks it
  // ignored, or why the record no longer matches this folder.
  function sourcesRecord(record, all) {
    const item = make("li");
    item.className = "sources-item";
    const app = sourcesApp(record);
    const name = hubStr(record.name) ? record.name : record.record_id;
    item.appendChild(make("strong", visible(name)));
    const words = [];
    if (record.provider_known === false) words.push(app + " does not know where it came from");
    else if (hubStr(record.provider)) words.push("from " + visible(record.provider));
    const installed = hubStr(record.installed_version);
    const stale = record.stale === true;
    if (installed) {
      words.push((stale ? app + " installed " : record.version_is_file_name === true ? "" : "version ") +
        sourcesVersion(record, record.installed_version));
    }
    if (stale) {
      const why = texts(record.stale_why);
      const parts = [];
      if (why.includes("version_differs") && objects(record.toc_versions).length) {
        parts.push(sourcesVersions(record.toc_versions));
      }
      if (why.includes("folders_missing") && texts(record.folders_missing).length) {
        parts.push("not here: " + texts(record.folders_missing).map(visible).join(", "));
      }
      // Another record of the same app that installs a folder this one claims.
      for (const id of texts(record.also_installed_by)) {
        const other = (all || []).find((r) => r.record_id === id && r.manager === record.manager);
        if (!other) continue;
        const otherName = hubStr(other.name) ? other.name : other.record_id;
        parts.push(app + "'s " + visible(otherName) + " record" +
          (hubStr(other.installed_version) ? " (" + sourcesVersion(other, other.installed_version) + ")" : "") +
          " also installs this folder");
      }
      words.push(app + "'s record no longer matches this folder" + (parts.length ? " (" + parts.join("; ") + ")" : ""));
    } else {
      if (record.ignored === true) words.push(app + " marks it ignored");
      if (record.update_available === true && hubStr(record.latest_version)) {
        words.push("update " + sourcesVersion(record, record.latest_version) + " available when " + app + " last checked");
      } else if (record.other_file_listed === true && hubStr(record.latest_version)) {
        words.push(app + " lists another file, " + visible(record.latest_version));
      }
    }
    item.appendChild(make("span", (words.length ? ": " + words.join(", ") : "") + "."));
    const here = texts(record.folders_here);
    if (here.length) {
      const folders = make("span", " Folders: " + here.map(visible).join(", ") + ".");
      folders.className = "sources-folders";
      item.appendChild(folders);
    }
    return item;
  }

  function sourcesList(box, what, items) {
    if (!items.length) return;
    sourcesLine(box, "sources-what", what);
    const list = make("ul");
    list.className = "sources-list";
    list.append(...items);
    box.appendChild(list);
  }

  // Which game folders an app's list is for, said first, as the command
  // reports it.
  function sourcesScope(item, read, file, scope) {
    const app = sourcesApp(file);
    const others = objects(scope.others).filter((o) => typeof o.folder === "string")
      .map((o) => shown(o.folder) + " (" + sourcesCount(hubNum(o.records), " addon") + ")").join("; ");
    const hinted = read.folders.filter((f) =>
      objects(f.same_name_as).some((c) => c.manager === file.manager)).length;
    const shares = hinted ? ", and " + sourcesCount(hinted, " folder") + " here " +
      (hinted === 1 ? "shares" : "share") + " a name with one of them" : "";
    const byName = hubNum(scope.by_name) || 0;
    if (scope.manages === false && byName === 0) {
      sourcesLine(item, "sources-clear", app + " does not manage this game folder" +
        (others ? "; its list is for " + others : "; its list holds no addon") + shares + ".");
      return;
    }
    if (byName > 0) {
      const why = file.settings_state === "missing" ? "its settings file is not there"
        : file.settings_state === "unreadable"
          ? "its settings file could not be read" + (hubStr(file.settings_error) ? ": " + visible(file.settings_error) : "")
          : sourcesCount(byName, " record") + " " + (byName === 1 ? "names" : "name") +
            (file.settings_path === file.path
              ? " a game folder its list does not describe"
              : " a game folder its settings do not list");
      sourcesLine(item, "sources-note", "wowlab cannot tell which game folder " + app + "'s list is for (" + why +
        "), so its records are matched to these addons by folder name.");
    }
    if (others) sourcesLine(item, "sources-note", app + "'s list also holds addons for " + others + shares + ".");
  }

  function sourcesBlock(read, several) {
    const item = make("li");
    if (several) item.appendChild(make("h4", visible(read.flavor)));
    if (read.error) sourcesLine(item, "sources-error", read.error);
    let anyRead = false;
    let managed = false;
    read.files.forEach((file, at) => {
      if (file.state === "read") {
        anyRead = true;
        const scope = read.scopes[at] || {};
        if (scope.manages !== false) managed = true;
        sourcesScope(item, read, file, scope);
        const n = hubNum(file.written_ns);
        const held = Array.isArray(file.records) ? file.records.length : null;
        sourcesLine(item, "sources-clear",
          sourcesApp(file) + "'s list" + (n === null ? "" : ", last written " + localTime(n)) + ": " +
          (held === 1 ? "one addon" : (held === null ? "?" : grouped(held)) + " addons") + ".");
      } else if (file.state === "unreadable") {
        sourcesLine(item, "sources-error", "wowlab could not read " + sourcesApp(file) + "'s list: " +
          (hubStr(file.error) ? visible(file.error) : "no reason given") + ".");
      }
    });
    if (!read.error && !anyRead && !read.files.some((f) => f.state === "unreadable")) {
      const apps = read.files.map(sourcesApp);
      sourcesLine(item, "sources-clear",
        "wowlab found no " + (apps.length ? apps.join(" or ") : "addon manager's") +
        " list on this computer, so it cannot tell where these addons came from.");
    }
    const records = read.records.filter((r) => r.installation !== "other_folder");
    const apps = [...new Set(records.map(sourcesApp))];
    for (const app of apps) {
      const own = records.filter((r) => sourcesApp(r) === app);
      sourcesList(item, "In " + app + "'s list",
        own.filter((r) => texts(r.folders_here).length > 0).map((r) => sourcesRecord(r, records)));
      sourcesList(item, "In " + app + "'s list, with none of their folders here",
        own.filter((r) => texts(r.folders_here).length === 0).map((r) => sourcesRecord(r, records)));
    }
    const both = read.folders.filter((f) => texts(f.managers).length > 1);
    if (both.length) {
      const names = texts(both[0].managers).map(visible);
      sourcesLine(item, "sources-what",
        "In both " + names.map((n) => n + "'s").join(" and ") + " lists (" + grouped(both.length) + ")");
      sourcesLine(item, "sources-both", both.map((f) => visible(f.folder)).join(", "));
    }
    const loose = read.folders.filter((f) => f.unclaimed === true).map((f) => visible(f.folder));
    if (loose.length) {
      const judged = read.judgedBy.length ? sourcesLists(read.judgedBy) : "the lists wowlab reads";
      sourcesLine(item, "sources-what", "Not in " + judged + " (" + grouped(loose.length) + ")");
      sourcesLine(item, "sources-loose", loose.join(", "));
    }
    if (anyRead && managed) {
      sourcesLine(item, "sources-note",
        "A record that no longer matches this folder means the folder changed after the app installed it: " +
        "by another of the app's records that carries the same folder, by hand, or by another app.");
    }
    return item;
  }

  function drawSources() {
    const several = sources.flavors.length > 1;
    byId("sources-lines").replaceChildren(...sources.flavors.map((r) => sourcesBlock(r, several)));
    alone(addonsTableSay, () => drawAddonsTable());
  }

  // ─── the confirm step (M14-02) ───

  // The note under a plan or a confirmed run. `#confirm-note` is a status
  // line inside `#confirm-box`: the box is shown first and the words set on
  // a later tick, because a status line that is hidden when its words change
  // is not read aloud. A note cleared in between is not written (EV-27).
  let confirmNoteSeq = 0;
  function confirmSay(text) {
    const seq = ++confirmNoteSeq;
    const note = byId("confirm-note");
    note.textContent = "";
    byId("confirm-box").hidden = false;
    setTimeout(() => {
      if (seq === confirmNoteSeq) note.textContent = text;
    }, 50);
  }

  function clearConfirm() {
    pending = null;
    confirmNoteSeq += 1;
    byId("confirm-box").hidden = true;
    byId("confirm-note").textContent = "";
    byId("plan-box").hidden = true;
    byId("plan-lines").textContent = "";
    byId("plan-lines").hidden = true;
    const button = byId("confirm");
    button.hidden = true;
    button.disabled = true;
    button.textContent = "Confirm";
    for (const { box } of inputs) box.classList.remove("needed");
  }

  // What the server said about a plan run: its note, and when it minted a
  // token, the plan under its heading, then Confirm named by the server's
  // label; the field to fill when it named one. The page adds no rule of its
  // own: no token, no plan heading and no Confirm. Focus goes to the plan's
  // heading, or to the field to fill.
  function showOffer(offer, command, params) {
    if (!offer || offer.stage !== "plan") return;
    const note = typeof offer.note === "string" ? offer.note : "";
    const token = typeof offer.token === "string" && offer.token ? offer.token : null;
    if (!note && !token) return;
    confirmSay(shown(note));
    if (token) {
      pending = { command: command, params: params, token: token };
      const lines = Array.isArray(offer.plan_lines)
        ? offer.plan_lines.filter((line) => typeof line === "string")
        : [];
      const planLines = byId("plan-lines");
      planLines.textContent = lines.map(shown).join("\n");
      planLines.hidden = lines.length === 0;
      byId("plan-box").hidden = false;
      const button = byId("confirm");
      if (typeof offer.label === "string" && offer.label) button.textContent = offer.label;
      button.hidden = false;
      button.disabled = false;
      byId("plan-heading").focus();
    }
    if (typeof offer.needs === "string") {
      for (const { param, input, box } of inputs) {
        if (param.name === offer.needs) {
          box.classList.add("needed");
          input.focus();
        }
      }
    }
  }

  function pick(command, button) {
    runSeq += 1;
    clearConfirm();
    current = command;
    inputs = [];
    for (const other of byId("commands").querySelectorAll("button")) {
      other.setAttribute("aria-pressed", "false");
    }
    button.setAttribute("aria-pressed", "true");
    byId("title").textContent = "wowlab " + command.path.join(" ");
    byId("help").textContent = command.help || "";
    const fields = byId("fields");
    fields.replaceChildren();
    for (const param of command.params) {
      if (!param.refused) {
        fields.appendChild(field(param));
      } else {
        const note = make("p", param.label + " is not offered here: " + param.refused);
        note.className = "field-refused";
        fields.appendChild(note);
      }
    }
    byId("run").disabled = false;
    byId("run").textContent = command.confirm ? "Show the plan" : "Run";
    showResult(null);
    byId("stderr").textContent = "";
    say("");
  }

  function collect() {
    const params = {};
    for (const { param, input } of inputs) {
      if (param.kind === "flag") {
        if (input.checked) params[param.name] = true;
      } else if (param.multiple) {
        const values = input.value.split("\n").filter((line) => line !== "");
        if (values.length) params[param.name] = values;
      } else if (input.value !== "") {
        params[param.name] = input.value;
      }
    }
    return params;
  }

  // The first field the command declares required that is empty, or null.
  function missing() {
    for (const entry of inputs) {
      const { param, input } = entry;
      if (!param.required || param.kind === "flag") continue;
      const empty = param.multiple
        ? input.value.split("\n").every((line) => line === "")
        : input.value === "";
      if (empty) return entry;
    }
    return null;
  }

  // One run from the form, or, with `confirming`, the confirmed run of the
  // plan the server offered: the same command and parameters, and its token.
  // A form with a required field left empty is not run: the field is marked
  // and focused, and the status line says which.
  async function run(confirming) {
    if (current === null) return;
    const command = current;
    let body;
    if (confirming) {
      if (pending === null || pending.command !== command) return;
      body = { command: command.path, params: pending.params, confirm: pending.token };
    } else {
      const empty = missing();
      if (empty !== null) {
        for (const { box } of inputs) box.classList.remove("needed");
        empty.box.classList.add("needed");
        say(empty.param.label + " is required: fill it in first.", true);
        empty.input.focus();
        return;
      }
      body = { command: command.path, params: withFlavor(command.path, collect()) };
    }
    clearConfirm();
    const seq = ++runSeq;
    const button = byId("run");
    button.disabled = true;
    const what = "wowlab " + command.path.join(" ");
    say(confirming ? "Running " + what + " --yes…" : command.confirm ? "Planning " + what + "…" : "Running " + what + "…");
    showResult(null);
    byId("stderr").textContent = "";
    try {
      const reply = await fetch(api("/api/run"), {
        method: "POST",
        cache: "no-store",
        credentials: "omit",
        headers: keyed({ "Content-Type": "application/json" }),
        body: JSON.stringify(body),
      });
      const result = await reply.json();
      if (reply.ok) backup.stale = true;
      if (seq !== runSeq) return;
      if (!reply.ok) {
        say("The server refused this request: " + (result.error || reply.status), true);
        return;
      }
      // A failed run's error report repeats the error line shown below it,
      // and names a class: it is not drawn.
      // A run of the confirm step keeps its report behind a closed
      // "Details": the plan above Confirm is what it shows first.
      showResult(errorReport(result) ? null : result.stdout, !result.confirm);
      byId("stderr").textContent = result.stderr;
      const stage = result.confirm && result.confirm.stage;
      // How the run ended, in the server's words (exit codes as words, and
      // "Plan" only for a plan that ended with its marker).
      const outcome = result.outcome && typeof result.outcome.text === "string" ? result.outcome : null;
      say(outcome ? outcome.text : "", Boolean(outcome && outcome.alert));
      // A field changed while the plan ran: the form no longer says what was
      // planned, so nothing is offered until the plan is shown again.
      if (stage === "plan" && JSON.stringify(withFlavor(command.path, collect())) === JSON.stringify(body.params)) {
        showOffer(result.confirm, command, body.params);
      } else if (stage === "plan") {
        confirmSay("A field changed while the plan ran: show the plan again to be offered Confirm.");
      } else if (stage === "confirmed" && typeof result.confirm.note === "string" && result.confirm.note) {
        // The journal record and the `wowlab undo` hint, or what to do after
        // a run stopped at its limit (M14-03); never a Confirm.
        confirmSay(shown(result.confirm.note));
      }
    } catch (error) {
      if (seq === runSeq) say("The request failed: " + error, true);
    } finally {
      if (seq === runSeq) {
        button.disabled = false;
        // After Confirm (which is gone now), focus goes to the sentence
        // that says how it ended, a refusal included.
        if (confirming) byId("status").focus();
      }
    }
  }

  async function load() {
    // With no key the server refuses, and the 403 below says what to do.
    let reply;
    try {
      reply = await fetch(api("/api/commands"), { cache: "no-store", credentials: "omit", headers: keyed() });
    } catch (error) {
      say("The server could not be reached: " + error, true);
      explorerSay("The server could not be reached: " + error, true);
      hubSay("The server could not be reached: " + error, true);
      return;
    }
    if (!reply.ok) {
      const refused = reply.status === 403 ? NO_SESSION : "The server refused the request (" + reply.status + ").";
      say(refused, true);
      explorerSay(refused, true);
      hubSay(refused, true);
      return;
    }
    const data = await reply.json();
    takeLinkOrigins(data.link_origins);
    takeImageOrigins(data.image_origins);
    drawSiteIcons(data.site_icons);
    if (typeof data.home === "string") home = data.home;
    if (typeof data.sep === "string" && data.sep) sep = data.sep;
    offeredCommands = Array.isArray(data.commands) ? data.commands : [];
    const list = byId("commands");
    for (const command of data.commands) {
      const button = make("button", command.path.join(" "));
      button.type = "button";
      button.setAttribute("aria-pressed", "false");
      if (command.excluded) {
        button.disabled = true;
        button.title = "Not offered in this version: " + command.excluded;
      } else {
        button.title = command.help || "";
        button.addEventListener("click", () => pick(command, button));
      }
      list.appendChild(button);
    }
    drawUndo();
    // The home tab first, then the whole install's tree, one run at a time.
    try {
      await loadHub();
    } catch (error) {
      hubSay(drawFailed(error), true);
    }
    await loadTree();
  }

  // ─── installing the wowlab addon from the roster (M25-02) ───
  // The missing card's "Install the wowlab addon" opens this dialog. It
  // reads the install's flavor folders from `install show --json`, asks
  // which game only when there is more than one, and runs `addon install`'s
  // plan (the server adds `--dry-run --json`) with the parameters the
  // Commands tab sends: the addon's name, and the flavor only with several.
  // Install is the confirm step: the plan's own command and parameters with
  // the server's one-time token; the server, never the page, adds the
  // answer yes. Undo runs `undo`'s plan and is offered Confirm only when
  // that plan takes back the install this dialog made (the server pins it
  // with `--expect`). Whether the game is running is the CLI's answer: its
  // refusal (the error report's `kind`) gets one plain sentence.
  // Every path and file name is shown as text.

  const ADDON_INSTALL = ["addon", "install"];
  const ADDON_UNDO = ["undo"];
  const ADDON_RUNNING = "Close World of Warcraft first; wowlab never writes while it runs.";
  const addonDialog = {
    seq: 0, // the latest read or run; an earlier one draws nothing
    flavors: [], // the flavor folders `install show` reported
    pending: null, // the install plan Confirm would run: { params, token }
    record: null, // the journal record of the install this dialog made
    undoPending: null, // the undo plan Confirm would run: { token }
    opener: null, // the button that opened the dialog, focused again on Close
    busy: false, // a confirmed run (Install or Confirm undo) is in flight
    flavor: null, // the game that run writes into, with several
  };

  function addonSay(text, isError) {
    const node = byId("addon-dialog-status");
    announce(node, text, Boolean(isError));
    node.classList.toggle("error", Boolean(isError));
  }

  function addonReport(result) {
    try {
      const value = JSON.parse(result.stdout);
      return value && typeof value === "object" && !Array.isArray(value) ? value : null;
    } catch (_) {
      return null;
    }
  }

  // A run the CLI refused because the game is running: its refusal of that
  // kind, with the words it uses when it saw the game. The same refusal when
  // it could not tell (an unknown process, a failed check) keeps the CLI's
  // own words, which say so.
  const ADDON_RUNNING_SAID = "the game client is running; close it and try again";
  function addonRunning(result) {
    const report = errorReport(result) ? addonReport(result) : null;
    return Boolean(report) && report.kind === "ClientRunningError" &&
      typeof report.message === "string" && report.message.endsWith(ADDON_RUNNING_SAID);
  }

  // A run that did not do what was asked: the game running, else the
  // command's own words. "Check again" plans again.
  function addonFailed(result, fallback) {
    byId("addon-dialog-again").hidden = false;
    if (result.timed_out) {
      addonSay("It stopped at its time limit before it finished.", true);
    } else if (addonRunning(result)) {
      addonSay(ADDON_RUNNING, true);
    } else {
      const text = String(result.stderr || "").trim();
      addonSay(text ? shown(text) : fallback, true);
    }
  }

  function clearAddonPlan() {
    addonDialog.pending = null;
    byId("addon-dialog-plan").hidden = true;
    byId("addon-dialog-where").textContent = "";
    byId("addon-dialog-files").replaceChildren();
    const install = byId("addon-dialog-install");
    install.hidden = true;
    install.disabled = true;
    byId("addon-dialog-again").hidden = true;
  }

  function resetAddonUndo(offered) {
    addonDialog.undoPending = null;
    const undo = byId("addon-dialog-undo");
    undo.textContent = "Undo";
    undo.hidden = !offered;
    undo.disabled = !offered;
  }

  // The plan as the report gives it: the folder, each file and whether it
  // is new, replaced or already the same, and whether a copy is there.
  function drawAddonPlan(report) {
    const files = (Array.isArray(report.files) ? report.files : []).filter((f) => typeof f === "string" && f);
    const changes = objects(report.plan).filter((i) => typeof i.path === "string");
    const unchanged = (Array.isArray(report.unchanged) ? report.unchanged : []).filter((f) => typeof f === "string");
    const folder = files.length ? files[0].split("/").slice(0, -1).join("/") : "";
    const base = typeof report.flavor_path === "string" ? report.flavor_path : "";
    const where = folder ? base + sep + folder.split("/").join(sep) : base;
    const there = changes.some((i) => i.before !== null) || unchanged.length > 0;
    let text = (changes.length ? "Into " : "Already in ") + shown(where) + ".";
    if (changes.length) text += there ? " A copy is already there: installing replaces it." : " Nothing is there yet.";
    const left = objects(report.left).length;
    if (left) text += " " + pluralWord(left, " other path") + " in that folder " + (left === 1 ? "is" : "are") + " left alone.";
    byId("addon-dialog-where").textContent = text;
    const list = byId("addon-dialog-files");
    const name = (path) => shown(path.split("/").pop());
    for (const file of files) {
      const item = changes.find((i) => i.path === file);
      const state = !item ? "unchanged" : item.before === null ? "new" : "replaced";
      list.appendChild(make("li", name(file) + " (" + state + ")"));
    }
    for (const item of changes) {
      if (item.after === null) list.appendChild(make("li", name(item.path) + " (deleted: not part of the addon)"));
    }
    byId("addon-dialog-plan").hidden = false;
    return changes.length;
  }

  function addonParams() {
    const params = { name: HOME_ADDON };
    if (addonDialog.flavors.length > 1) params.flavor = byId("addon-dialog-flavor").value;
    return params;
  }

  // The plan run; Install is offered only when the server minted a token
  // and the plan changes something.
  async function planAddon() {
    const seq = ++addonDialog.seq;
    clearAddonPlan();
    addonSay("Working out what installing would change…", false);
    const params = addonParams();
    const reply = await postRun({ command: ADDON_INSTALL, params: params });
    if (seq !== addonDialog.seq) return;
    if (reply.error) {
      addonSay(reply.error, true);
      byId("addon-dialog-again").hidden = false;
      return;
    }
    const result = reply.result;
    const report = addonReport(result);
    if (result.exit_code !== 0 || !report || report.dry_run !== true) {
      addonFailed(result, "wowlab could not work out what installing would change.");
      return;
    }
    const changes = drawAddonPlan(report);
    const offer = result.confirm && result.confirm.stage === "plan" ? result.confirm : null;
    const token = offer && typeof offer.token === "string" && offer.token ? offer.token : null;
    if (!changes) {
      addonSay("The wowlab addon is already installed here and up to date: nothing to do.", false);
      return;
    }
    if (!token) {
      addonSay("This page cannot install it: run wowlab addon install " + HOME_ADDON + " in a terminal.", true);
      return;
    }
    addonDialog.pending = { params: params, token: token };
    addonSay("", false);
    const install = byId("addon-dialog-install");
    install.hidden = false;
    install.disabled = false;
    byId("addon-dialog-plan-heading").focus();
  }

  // While a confirmed run is in flight, nothing else may start or hide its
  // result: the game picker, Check again and Close are off, Escape and the
  // card's button do nothing, and a changed picker goes back to the game
  // the run writes into. The run's result is always drawn.
  function addonBusy(on) {
    addonDialog.busy = on;
    byId("addon-dialog-flavor").disabled = on;
    byId("addon-dialog-close").disabled = on;
    byId("addon-dialog-again").disabled = on;
  }

  // The plan's own command and parameters, and the server's token; one
  // click, one run.
  async function confirmAddon() {
    const plan = addonDialog.pending;
    if (plan === null || addonDialog.busy) return;
    addonDialog.pending = null;
    ++addonDialog.seq;
    addonDialog.flavor = typeof plan.params.flavor === "string" ? plan.params.flavor : null;
    const install = byId("addon-dialog-install");
    install.disabled = true;
    install.hidden = true;
    addonBusy(true);
    addonSay("Installing…", false);
    const reply = await postRun({ command: ADDON_INSTALL, params: plan.params, confirm: plan.token });
    addonBusy(false);
    if (reply.error) {
      addonSay(reply.error, true);
      byId("addon-dialog-again").hidden = false;
      return;
    }
    const result = reply.result;
    const report = addonReport(result);
    if (result.exit_code !== 0 || !report || report.applied !== true) {
      addonFailed(result, "The addon was not installed.");
      return;
    }
    addonDialog.record = hubStr(report.transaction);
    // A new addon folder: the Addons table's scans are dropped (M25-54).
    dropAddonScans();
    resetAddonUndo(addonDialog.record !== null);
    addonSay("Installed. It loads the next time you start the game: log in and out once with each character.", false);
    byId("addon-dialog-title").focus();
  }

  // Undo: `undo`'s plan first, offered Confirm only when it takes back this
  // install; then the plan's token, which the server pins to that record.
  async function undoAddon() {
    if (addonDialog.busy) return;
    if (addonDialog.undoPending !== null) {
      await confirmAddonUndo();
      return;
    }
    const record = addonDialog.record;
    if (record === null) return;
    const seq = ++addonDialog.seq;
    byId("addon-dialog-undo").disabled = true;
    addonSay("Working out what Undo would put back…", false);
    const reply = await postRun({ command: ADDON_UNDO, params: {} });
    if (seq !== addonDialog.seq) return;
    byId("addon-dialog-undo").disabled = false;
    if (reply.error) {
      addonSay(reply.error, true);
      return;
    }
    const result = reply.result;
    const report = addonReport(result);
    const offer = result.confirm && result.confirm.stage === "plan" ? result.confirm : null;
    const token = offer && typeof offer.token === "string" && offer.token ? offer.token : null;
    if (report && hubStr(report.undone) && report.undone !== record) {
      addonSay("wowlab changed something else after this install, so Undo here would take that back instead. " +
        "Undo on the Backups page shows what it would take back.", true);
      return;
    }
    if (!token || !report || report.undone !== record) {
      addonFailed(result, "Undo could not work out what it would put back.");
      return;
    }
    addonDialog.undoPending = { token: token };
    byId("addon-dialog-undo").textContent = "Confirm undo";
    addonSay("Confirm undo puts the addon folder back as it was before this install.", false);
  }

  async function confirmAddonUndo() {
    const plan = addonDialog.undoPending;
    if (plan === null || addonDialog.busy) return;
    addonDialog.undoPending = null;
    ++addonDialog.seq;
    const undo = byId("addon-dialog-undo");
    undo.disabled = true;
    addonBusy(true);
    addonSay("Undoing…", false);
    const reply = await postRun({ command: ADDON_UNDO, params: {}, confirm: plan.token });
    addonBusy(false);
    if (reply.error) {
      resetAddonUndo(true);
      addonSay(reply.error, true);
      return;
    }
    const result = reply.result;
    const report = addonReport(result);
    if (result.exit_code !== 0 || !report || report.applied !== true) {
      resetAddonUndo(true);
      addonFailed(result, "Nothing was undone.");
      return;
    }
    addonDialog.record = null;
    // The addon folder is back as it was: the scans are dropped (M25-54).
    dropAddonScans();
    resetAddonUndo(false);
    clearAddonPlan();
    addonSay("Undone: the addon folder is as it was before this install.", false);
    byId("addon-dialog-title").focus();
  }

  // The dialog, opened from the missing card: the game folders first, then
  // the plan for the one picked (the header's game when it has one).
  async function openAddonDialog(opener) {
    if (addonDialog.busy) {
      byId("addon-dialog-title").focus();
      return;
    }
    const seq = ++addonDialog.seq;
    addonDialog.opener = opener || null;
    addonDialog.flavors = [];
    addonDialog.record = null;
    clearAddonPlan();
    resetAddonUndo(false);
    byId("addon-dialog-flavor-box").hidden = true;
    byId("addon-dialog").hidden = false;
    byId("addon-dialog-title").focus();
    addonSay("Looking for your game…", false);
    const reply = await runJson(["install", "show"], {}, false, true);
    if (seq !== addonDialog.seq) return;
    const flavors = reply.data
      ? objects(reply.data.flavors).map((f) => f.folder).filter((f) => typeof f === "string" && f !== "")
      : [];
    if (!flavors.length) {
      addonSay(reply.error ? shown(reply.error) : "wowlab found no game folder to install into.", true);
      byId("addon-dialog-again").hidden = false;
      return;
    }
    addonDialog.flavors = flavors;
    const select = byId("addon-dialog-flavor");
    select.replaceChildren();
    for (const folder of flavors) {
      const option = make("option", gameName(folder));
      option.value = folder;
      select.appendChild(option);
    }
    select.value = flavors.includes(runFlavor.picked) ? runFlavor.picked : flavors[0];
    byId("addon-dialog-flavor-box").hidden = flavors.length < 2;
    await planAddon();
  }

  function closeAddonDialog() {
    if (addonDialog.busy) return;
    addonDialog.seq += 1;
    clearAddonPlan();
    resetAddonUndo(false);
    addonDialog.record = null;
    byId("addon-dialog").hidden = true;
    addonSay("", false);
    if (addonDialog.opener) addonDialog.opener.focus();
  }

  byId("addon-dialog-flavor").addEventListener("change", () => {
    if (!addonDialog.busy) {
      planAddon();
    } else if (addonDialog.flavor !== null) {
      byId("addon-dialog-flavor").value = addonDialog.flavor;
    }
  });
  byId("addon-dialog-install").addEventListener("click", () => confirmAddon());
  byId("addon-dialog-undo").addEventListener("click", () => undoAddon());
  byId("addon-dialog-again").addEventListener("click", () => {
    if (addonDialog.busy) return;
    if (addonDialog.flavors.length) planAddon();
    else openAddonDialog(addonDialog.opener);
  });
  byId("addon-dialog-close").addEventListener("click", () => closeAddonDialog());
  byId("addon-dialog").addEventListener("keydown", (event) => {
    if (event.key === "Escape") closeAddonDialog();
  });

  // ─── the result: a generic JSON tree (M13-26) ─────────────────────────────
  // One run's stdout, when it is one JSON document, drawn as a collapsible,
  // read-only tree: an object or array is a <details> whose children are
  // drawn the first time it opens, at most JT_BATCH at a time. Every key and
  // value goes in through textContent. The output as printed stays one click
  // away, exact, because JSON.parse rounds integers past 2^53.

  const JT_BATCH = 200;

  function jtKind(value) {
    if (value === null) return "null";
    if (Array.isArray(value)) return "array";
    return typeof value; // "object", "string", "number" or "boolean"
  }

  // Shown escaped as \uXXXX, because they could reorder, hide or break what
  // a key or value says: the class `visible` escapes, every control (C0,
  // DEL, C1), format character (bidi marks and overrides, zero-width
  // characters, soft hyphen, invisible operators, interlinear annotation,
  // tag characters) and line or paragraph separator. A character past
  // U+FFFF is written as its surrogate pair, as JSON spells it.
  // JSON.stringify already escapes C0 controls and lone surrogates.
  const JT_HIDDEN = /[\p{Cc}\p{Cf}\p{Zl}\p{Zp}]/gu;

  function jtEscape(ch) {
    let out = "";
    for (let i = 0; i < ch.length; i++) {
      out += "\\u" + ch.charCodeAt(i).toString(16).toUpperCase().padStart(4, "0");
    }
    return out;
  }

  function jtQuote(text) {
    return JSON.stringify(text).replace(JT_HIDDEN, jtEscape);
  }

  // An object's key in JSON form; an array's index (a number) as it is.
  function jtKey(key) {
    const span = make("span", typeof key === "number" ? String(key) : jtQuote(key));
    span.className = "jt-key";
    return span;
  }

  function jtScalar(value) {
    const kind = jtKind(value);
    const span = make("span", kind === "string" ? jtQuote(value) : String(value));
    span.className = "jt-value jt-" + kind;
    return span;
  }

  function jtFill(box, entries, from) {
    const end = Math.min(entries.length, from + JT_BATCH);
    for (let i = from; i < end; i++) {
      box.appendChild(jtNode(entries[i][0], entries[i][1]));
    }
    if (end < entries.length) {
      const more = make("button", "Show more (" + (entries.length - end) + " left)");
      more.type = "button";
      more.className = "jt-more";
      more.addEventListener("click", () => {
        more.remove();
        jtFill(box, entries, end);
      });
      box.appendChild(more);
    }
  }

  function jtNode(key, value) {
    const kind = jtKind(value);
    if (kind !== "object" && kind !== "array") {
      const row = make("div");
      row.className = "jt-leaf";
      if (key !== null) row.appendChild(jtKey(key));
      row.appendChild(jtScalar(value));
      return row;
    }
    const entries =
      kind === "array" ? value.map((item, i) => [i, item]) : Object.entries(value);
    const node = make("details");
    node.className = "jt-node";
    const summary = make("summary");
    if (key !== null) summary.appendChild(jtKey(key));
    const open = kind === "array" ? "[" : "{";
    const close = kind === "array" ? "]" : "}";
    const count = make("span", open + entries.length + close);
    count.className = "jt-count";
    summary.appendChild(count);
    node.appendChild(summary);
    const box = make("div");
    box.className = "jt-children";
    node.appendChild(box);
    let drawn = false;
    node.addEventListener("toggle", () => {
      if (node.open && !drawn) {
        drawn = true;
        jtFill(box, entries, 0);
      }
    });
    return node;
  }

  // Whether a failed run printed only its error report on stdout: an object
  // with exactly `kind`, `message` and `exit_code`, the run's own exit code,
  // and optionally `notes`, an array (the lines after the error).
  function errorReport(result) {
    if (result.exit_code === 0 || typeof result.stdout !== "string") return false;
    let value;
    try {
      value = JSON.parse(result.stdout);
    } catch (_) {
      return false;
    }
    if (!value || typeof value !== "object" || Array.isArray(value)) return false;
    const keys = Object.keys(value).sort().join(",");
    const notes = keys === "exit_code,kind,message,notes" && Array.isArray(value.notes);
    return (keys === "exit_code,kind,message" || notes) && value.exit_code === result.exit_code;
  }

  // Shows one run's stdout under "Details": a tree when it is one JSON
  // document, else the text as printed. "Details" is open when `open`, else
  // closed (a run of the confirm step). null clears the result.
  function showResult(stdout, open) {
    const details = byId("result-details");
    const tree = byId("result-tree");
    const raw = byId("result-raw");
    tree.replaceChildren();
    tree.hidden = true;
    raw.hidden = true;
    raw.open = false;
    details.hidden = !stdout;
    details.open = Boolean(open);
    byId("stdout").textContent = stdout || "";
    if (!stdout) return;
    let value;
    try {
      value = JSON.parse(stdout);
    } catch (_) {
      raw.hidden = false;
      raw.open = true;
      return;
    }
    const root = jtNode(null, value);
    tree.appendChild(root);
    if (root.tagName === "DETAILS") root.open = true;
    tree.hidden = false;
    raw.hidden = false;
  }

  byId("run").addEventListener("click", () => run(false));
  byId("confirm").addEventListener("click", () => run(true));
  // A field changed after the plan: the plan shown is no longer the form's,
  // so its Confirm goes until the plan is shown again.
  for (const event of ["input", "change"]) {
    byId("fields").addEventListener(event, () => {
      if (pending !== null) clearConfirm();
    });
  }

  // ─── share strings (M22-19) ───
  // The Addons view's Share strings panel: a pasted string is read with
  // `share show --json`, compared with `share diff --json` (with another
  // string, or a GRIP-EMS CVar profile with Config.wtf, `--config`), and kept
  // with `share save --json`. The string goes to the command as its argument,
  // never through a file. What a string holds is text from someone else: it
  // reaches the page only through `visible()`, as text, never in an
  // attribute, a class or an id.
  const shareView = {
    seq: 0, // the latest run; an earlier one draws nothing
    shown: null, // the ShareShowReport on show
  };
  // The server reads at most 64 KiB of a request; a longer string is said to
  // be too long here rather than refused there.
  const SHARE_MAX_CHARS = 60000;
  const SHARE_ROWS = 2000;

  function shareSay(text, isError) {
    const node = byId("share-status");
    announce(node, text, Boolean(isError));
    node.classList.toggle("error", Boolean(isError));
  }

  // A table from rows of cell texts; every cell is text.
  function shareTable(caption, heads, rows) {
    const table = make("table");
    table.appendChild(make("caption", caption));
    const head = make("tr");
    for (const text of heads) head.appendChild(make("th", text));
    const thead = make("thead");
    thead.appendChild(head);
    table.appendChild(thead);
    const body = make("tbody");
    for (const cells of rows) {
      const tr = make("tr");
      for (const cell of cells) tr.appendChild(make("td", visible(String(cell))));
      body.appendChild(tr);
    }
    table.appendChild(body);
    return table;
  }

  function shareValue(type, value, cut) {
    const text = typeof value === "string" ? value : "";
    const more = cut ? "…" : "";
    return type === "text" ? "“" + text + more + "”" : text + more;
  }

  function shareFacts(facts) {
    const list = make("ul");
    list.className = "share-facts";
    for (const fact of listOf(facts)) {
      if (fact && typeof fact.name === "string" && typeof fact.value === "string") {
        list.appendChild(make("li", visible(fact.name + ": " + fact.value)));
      }
    }
    return list;
  }

  function shareWords(report) {
    return typeof report.words === "string" ? visible(report.words) : "";
  }

  function drawShareShow(report) {
    const box = byId("share-result");
    box.replaceChildren();
    box.appendChild(make("p", shareWords(report)));
    if (listOf(report.facts).length) box.appendChild(shareFacts(report.facts));
    const rows = listOf(report.rows).map((row) => [
      row.path || "(the whole string)", shareValue(row.type, row.value, row.cut)]);
    if (rows.length) box.appendChild(shareTable("Values", ["Where", "Value"], rows));
    if (report.rows_left_out) {
      box.appendChild(make("p", pluralWord(report.rows_left_out, " more value") +
        " not listed here; wowlab share show --rows lists more."));
    }
    byId("share-config").hidden = !(report.kind === "grip-cvar" && report.state === "decoded");
  }

  function drawShareDiff(report) {
    const box = byId("share-result");
    box.replaceChildren();
    box.appendChild(make("p", shareWords(report)));
    const c = report.comparison;
    const cfg = report.config;
    if (c && listOf(c.changes).length) {
      box.appendChild(shareTable("Differences", ["Where", "Change", "First", "Second"],
        listOf(c.changes).map((ch) => [
          ch.path, ch.change,
          ch.before === null || ch.before === undefined ? "" : shareValue(ch.before_type, ch.before),
          ch.after === null || ch.after === undefined ? "" : shareValue(ch.after_type, ch.after),
        ])));
      if (c.changes_left_out) {
        box.appendChild(make("p", pluralWord(c.changes_left_out, " more difference") + " not listed here."));
      }
    }
    if (cfg && listOf(cfg.cvars).length) {
      const states = { same: "the same", differs: "different", not_set: "not set" };
      box.appendChild(shareTable("CVars", ["CVar", "Profile", "Config.wtf", ""],
        listOf(cfg.cvars).map((cv) => [
          cv.name, cv.profile_value,
          typeof cv.config_value === "string" ? cv.config_value : "",
          states[cv.state] || "",
        ])));
    }
  }

  // The text in a box, or null after saying why there is none to send.
  function sharePasted(id) {
    const text = byId(id).value.trim();
    if (!text) {
      shareSay("Paste a share string first.", true);
      return null;
    }
    if (text.length > SHARE_MAX_CHARS) {
      shareSay("This string is too long for the page. Save it in a text file and run " +
        "wowlab share show --file with that file.", true);
      return null;
    }
    return text;
  }

  // One run's reply drawn by `draw`, unless a later run started meanwhile.
  // `run` starts the command; the commands are named where it is called.
  async function shareRun(name, busy, run, draw) {
    const seq = ++shareView.seq;
    shareSay(busy, false);
    const reply = await run();
    if (seq !== shareView.seq) return;
    const report = reply.data;
    if (reply.error || !report || typeof report !== "object") {
      shareSay(reply.error ? shown(reply.error) : "wowlab " + name +
        " printed something this page does not know.", true);
      return;
    }
    draw(report);
  }

  async function showShare() {
    const text = sharePasted("share-text");
    if (text === null) return;
    await shareRun("share show", "Reading the string…",
      () => runJson(["share", "show"], { string: text, rows: SHARE_ROWS }), (report) => {
        shareView.shown = report;
        drawShareShow(report);
        shareSay("", false);
      });
  }

  async function diffShare() {
    const first = sharePasted("share-text");
    if (first === null) return;
    const second = sharePasted("share-other");
    if (second === null) return;
    if (first.length + second.length > SHARE_MAX_CHARS) {
      shareSay("These two strings are too long for the page together. Save them in text " +
        "files and run wowlab share diff --file with each.", true);
      return;
    }
    await shareRun("share diff", "Comparing…",
      () => runJson(["share", "diff"], { strings: [first, second], rows: SHARE_ROWS }), (report) => {
        drawShareDiff(report);
        shareSay("", false);
      });
  }

  async function configShare() {
    const text = sharePasted("share-text");
    if (text === null) return;
    await shareRun("share diff", "Comparing with your game settings…",
      () => runJson(["share", "diff"], { strings: [text], config: true, rows: SHARE_ROWS }), (report) => {
        drawShareDiff(report);
        shareSay("", false);
      });
  }

  async function saveShare() {
    const text = sharePasted("share-text");
    if (text === null) return;
    await shareRun("share save", "Keeping a copy…",
      () => runJson(["share", "save"], { string: text }), (report) => {
        shareSay(typeof report.words === "string" ? shown(report.words) : "Kept.", false);
      });
  }

  byId("share-show").addEventListener("click", () => showShare());
  byId("share-diff").addEventListener("click", () => diffShare());
  byId("share-config").addEventListener("click", () => configShare());
  byId("share-save").addEventListener("click", () => saveShare());
  byId("share-text").addEventListener("input", () => {
    byId("share-config").hidden = true;
  });

  // ─── the model viewer (M25-16) ───

  // The model viewer (ADR-0034): a <wowlab-model> element that draws one
  // glTF 2.0 binary (.glb) with three.js, turned by dragging and zoomed by
  // the wheel or a pinch. three.js is the pinned copy the server ships under
  // /vendor/three/, named by the page's import map; it is imported only
  // when a model is first shown, never at first paint. The model's bytes
  // come from the caller: the element fetches nothing itself, and what is
  // drawn (which parts, which textures) was decided in Python when the file
  // was written (§14.5 D3). Nothing here holds a game rule.
  // Every vendored file is imported by the page itself, one after another in
  // the order they import each other, so a file's own imports are already
  // loaded when it asks for them. The import map gives each its integrity
  // and the CSP names each hash; WebKit checks those only for an import the
  // page makes, and refuses a module that another module is first to ask for.
  const VIEWER_MODULES = [
    "three/core",
    "three",
    "three/addons/utils/BufferGeometryUtils.js",
    "three/addons/utils/SkeletonUtils.js",
    "three/addons/loaders/GLTFLoader.js",
    "three/addons/controls/OrbitControls.js",
  ];
  const VIEWER_FIELD_OF_VIEW = 35;
  let viewerModules = null;

  async function importInOrder() {
    const loaded = [];
    for (const name of VIEWER_MODULES) loaded.push(await import(name));
    return { three: loaded[1], loader: loaded[4], controls: loaded[5] };
  }

  function loadViewerModules() {
    if (viewerModules === null) {
      const loading = importInOrder();
      viewerModules = loading;
      // A failed load is tried again the next time a model is shown.
      loading.catch(() => {
        if (viewerModules === loading) viewerModules = null;
      });
    }
    return viewerModules;
  }

  function defineModelViewer() {
    if (typeof customElements === "undefined" || typeof HTMLElement === "undefined") return;
    if (customElements.get("wowlab-model")) return;

    class ModelViewer extends HTMLElement {
      constructor() {
        super();
        this.view = null;
        this.shown = 0;
      }

      connectedCallback() {
        this.setAttribute("role", "img");
        if (!this.hasAttribute("aria-label")) {
          this.setAttribute("aria-label", "3D model: drag to turn it, scroll or pinch to zoom");
        }
      }

      disconnectedCallback() {
        this.shown += 1;
        this.clear();
      }

      // Frees what the last model held: its WebGL context, geometry,
      // materials and textures, and the pointer listeners on its canvas.
      clear() {
        const view = this.view;
        this.view = null;
        if (!view) return;
        view.resize.disconnect();
        view.controls.dispose();
        view.scene.traverse((node) => {
          if (node.geometry) node.geometry.dispose();
          const materials = Array.isArray(node.material) ? node.material : node.material ? [node.material] : [];
          for (const material of materials) {
            for (const value of Object.values(material)) {
              if (value && value.isTexture) value.dispose();
            }
            material.dispose();
          }
        });
        view.renderer.dispose();
        view.renderer.forceContextLoss();
        this.replaceChildren();
      }

      note(words) {
        const p = document.createElement("p");
        p.className = "model-note";
        p.textContent = words;
        this.replaceChildren(p);
        return false;
      }

      // Shows the .glb in `bytes` (an ArrayBuffer), replacing any model shown
      // before. Resolves true once it is drawn; false, with a sentence in its
      // place, when it cannot be, or when another model was asked for since.
      async show(bytes) {
        const ticket = ++this.shown;
        this.clear();
        const current = () => ticket === this.shown && this.isConnected;
        let three;
        let loaderModule;
        let controlsModule;
        try {
          ({ three, loader: loaderModule, controls: controlsModule } = await loadViewerModules());
        } catch {
          return current() ? this.note("The 3D view could not be loaded.") : false;
        }
        if (!current()) return false;
        let gltf;
        try {
          gltf = await new loaderModule.GLTFLoader().parseAsync(bytes, "");
        } catch {
          return current() ? this.note("This model cannot be read.") : false;
        }
        if (!current()) return false;
        const box = new three.Box3().setFromObject(gltf.scene);
        if (box.isEmpty()) return this.note("This model has nothing to draw.");
        let renderer;
        try {
          renderer = new three.WebGLRenderer({ antialias: true, alpha: true });
        } catch {
          return this.note("This browser cannot draw 3D here.");
        }
        const canvas = renderer.domElement;
        canvas.className = "model-canvas";
        const scene = new three.Scene();
        scene.add(new three.HemisphereLight("white", "#404040", 2.5));
        const sun = new three.DirectionalLight("white", 2);
        sun.position.set(1, 2, 3);
        scene.add(sun);
        scene.add(gltf.scene);
        // Framed from the front (glTF's +Z), the whole model in view.
        const centre = box.getCenter(new three.Vector3());
        const radius = Math.max(box.getSize(new three.Vector3()).length() / 2, 1e-3);
        const distance = radius / Math.sin(((VIEWER_FIELD_OF_VIEW / 2) * Math.PI) / 180);
        const camera = new three.PerspectiveCamera(VIEWER_FIELD_OF_VIEW, 1, distance / 100, distance * 100);
        camera.position.set(centre.x, centre.y, centre.z + distance);
        const controls = new controlsModule.OrbitControls(camera, canvas);
        controls.target.copy(centre);
        controls.enablePan = false;
        controls.minDistance = distance / 4;
        controls.maxDistance = distance * 4;
        const draw = () => renderer.render(scene, camera);
        const fit = () => {
          const width = Math.max(this.clientWidth, 1);
          const height = Math.max(this.clientHeight, 1);
          renderer.setPixelRatio(window.devicePixelRatio || 1);
          renderer.setSize(width, height, false);
          camera.aspect = width / height;
          camera.updateProjectionMatrix();
          draw();
        };
        const resize = new ResizeObserver(fit);
        this.view = { renderer, scene, camera, controls, draw, resize };
        this.replaceChildren(canvas);
        controls.addEventListener("change", draw);
        controls.update();
        resize.observe(this);
        fit();
        return true;
      }
    }

    customElements.define("wowlab-model", ModelViewer);
  }

  defineModelViewer();

  // ─── practice (M22-20) ───
  // One stretch of your play from a combat log, from `log practice --json`:
  // the log's segments as a table, and a row's button reads that segment's
  // summary (`--segment`). Spell, buff and unit names are the log's own text:
  // they reach the page only as text, through `visible()`, never in an
  // attribute, a class or an id. The view adds itself to the tab lists
  // above, so those lists and `showTab` stay as they were.
  // M25-14: a summary's timeline is drawn as a strip (each cast and the time
  // it kept you busy, and each idle stretch of a global cooldown or more),
  // with the idle stretches as a table. "Compare other segments with this
  // one" keeps the segment shown as the base; a segment row's Compare then
  // runs `--segment N --with M --with-file F` and draws the two side by
  // side, the differences marked. The Live card's match opens here as a
  // window (`--since`, `--until`) on its log. The strip's shapes go through
  // the number-only SVG helpers; no log text reaches them.
  const practiceView = {
    seq: 0, // the latest read; an earlier one draws nothing
    report: null, // the PracticeReport on show
    filled: false, // the log picker holds the report's logs
    base: null, // the segment others are compared with: { file, index }
    window: null, // a match from the Live card: { file, since, until, zone }
  };
  SECTIONS.characters.push("practice");
  TABS.push("practice");
  VIEWS.push("practice");

  // The timeline strip's drawing box, in its own units.
  const PRACTICE_STRIP = { width: 1000, height: 50, left: 8, right: 8, busy: 12, idle: 26, axis: 36 };

  function practiceSay(text, isError) {
    const node = byId("practice-status");
    announce(node, text, Boolean(isError));
    node.classList.toggle("error", Boolean(isError));
  }

  function practicePct(share) {
    return typeof share === "number" ? Math.round(share * 100) + "%" : "";
  }

  function practiceSeconds(value) {
    return typeof value === "number" ? value.toFixed(1) + " s" : "";
  }

  function practiceClock(timestamp) {
    if (typeof timestamp !== "string") return "";
    const time = timestamp.split(" ").pop() || "";
    return time.split(".")[0];
  }

  // The file name of a report's log (`file` is relative to the flavor folder).
  function practiceFile(report) {
    return report && typeof report.file === "string" ? report.file.split("/").pop() : "";
  }

  // A table from rows of cell texts; every cell is text. `marked`: the
  // indexes of the rows drawn as marked (M25-14).
  function practiceTable(caption, heads, rows, marked) {
    const table = make("table");
    table.appendChild(make("caption", caption));
    const head = make("tr");
    for (const text of heads) head.appendChild(make("th", text));
    const thead = make("thead");
    thead.appendChild(head);
    table.appendChild(thead);
    const body = make("tbody");
    rows.forEach((cells, i) => {
      const tr = make("tr");
      if (marked && marked.includes(i)) tr.classList.add("practice-marked");
      for (const cell of cells) {
        const td = make("td");
        if (cell !== null && typeof cell === "object") td.appendChild(cell);
        else td.textContent = visible(String(cell));
        tr.appendChild(td);
      }
      body.appendChild(tr);
    });
    table.appendChild(body);
    return table;
  }

  function fillPracticeLogs(report) {
    const select = byId("practice-log");
    const logs = listOf(report.logs).filter((name) => typeof name === "string");
    const chosen = practiceFile(report);
    select.replaceChildren();
    for (const name of logs.slice().reverse()) {
      const option = make("option", visible(name));
      option.value = name;
      if (name === chosen) option.selected = true;
      select.appendChild(option);
    }
    if (logs.includes(chosen)) select.value = chosen;
    practiceView.filled = true;
  }

  function drawPracticeSegments(report) {
    const box = byId("practice-segments");
    box.replaceChildren();
    const segments = listOf(report.segments);
    if (!segments.length) {
      const between = practiceView.window ? " between the match's start and end" : "";
      box.appendChild(make("p", report.file ? "Nothing you cast or hit is in this log" + between + "." : "No combat log yet."));
      return;
    }
    const base = practiceView.base;
    const file = practiceFile(report);
    const rows = segments.map((seg) => {
      const actions = make("span");
      const button = make("button", "Show");
      button.type = "button";
      button.addEventListener("click", () => loadPractice(seg.index));
      actions.appendChild(button);
      const same = base && !practiceView.window && base.file === file && base.index === seg.index;
      if (base && !same) {
        const compare = make("button", "Compare");
        compare.type = "button";
        compare.addEventListener("click", () => loadPractice(seg.index, { compare: true }));
        actions.appendChild(compare);
      }
      return [
        String(seg.index),
        practiceClock(seg.start) + " to " + practiceClock(seg.end),
        practiceSeconds(seg.seconds),
        grouped(seg.casts),
        grouped(seg.damage),
        listOf(seg.targets).join(", "),
        actions,
      ];
    });
    box.appendChild(practiceTable("Segments", ["#", "When", "Length", "Casts", "Damage", "Hit", ""], rows));
    if (practiceView.window) {
      box.appendChild(make("p", "Between the match's start and end, what you cast and hit is one segment, " +
        "however long the pauses; a new log header splits it. A battleground's match holds the wait before " +
        "the gates open, your deaths and the waits at the graveyard: idle time there was not yours to use, " +
        "and the idle stretches below name the deaths and the debuffs on you."));
    } else if (typeof report.gap === "number") {
      box.appendChild(make("p", "A segment ends after " + report.gap + " s with no cast of yours and no hit by " +
        "you or your pets; your pets' hits keep it open."));
    }
  }

  // A segment's timeline (M25-14): the strip, hidden from screen readers,
  // then the same idle stretches as a table, which is what one reads.
  function practiceTimeline(s, caption) {
    const box = make("div");
    box.className = "practice-timeline";
    const t = s && s.timeline && typeof s.timeline === "object" ? s.timeline : null;
    if (!t || typeof t.seconds !== "number") {
      box.appendChild(make("p", visible(caption + ": no timeline.")));
      return box;
    }
    const castList = listOf(t.casts).filter((c) => c && typeof c === "object");
    const idle = listOf(t.idle).filter((i) => i && typeof i === "object");
    const idleWords = idle.length
      ? "idle for a global cooldown or more " + pluralWord(idle.length, " time") + ", " +
        pluralWord(t.idle_gcds || 0, " global cooldown") + " in all (" + practiceSeconds(t.idle_seconds) + ")"
      : "never idle for a global cooldown or more";
    box.appendChild(make("p", visible(caption + ": " + pluralWord(castList.length, " cast") + " in " +
      practiceSeconds(t.seconds) + ", " + idleWords + ".")));
    const k = PRACTICE_STRIP;
    const span = t.seconds > 0 ? t.seconds : 1;
    const across = k.width - k.left - k.right;
    const x = (v) => k.left + (across * Math.min(Math.max(Number(v) || 0, 0), span)) / span;
    const chart = svgChart(k.width, k.height);
    svgLine(chart, [[k.left, k.axis], [k.width - k.right, k.axis]], "history-axis");
    for (const c of castList) {
      if (c.end > c.start) svgLine(chart, [[x(c.start), k.busy], [x(c.end), k.busy]], "practice-busy");
    }
    // A cast that failed while being cast was busy until it failed (D1).
    for (const f of listOf(t.fails).filter((v) => v && typeof v === "object")) {
      if (f.at > f.start) svgLine(chart, [[x(f.start), k.busy], [x(f.at), k.busy]], "practice-failed");
    }
    for (const i of idle) svgLine(chart, [[x(i.start), k.idle], [x(i.end), k.idle]], "practice-idle");
    for (const c of castList) svgDot(chart, x(c.at), k.busy, 3, "practice-cast");
    svgLabel(chart, k.left, k.height - 2, "0 s", "practice-tick");
    svgLabel(chart, k.width - k.right, k.height - 2, practiceSeconds(t.seconds), "practice-tick-end");
    box.appendChild(chart);
    const key = make("p", "On the strip: busy casting or on the global cooldown on top (a cast that failed " +
      "while being cast in the lighter shade), a dot at each cast, idle for a global cooldown or more below it.");
    key.className = "practice-key";
    box.appendChild(key);
    if (idle.length) {
      box.appendChild(practiceTable("Idle stretches",
        ["At", "Idle", "Global cooldowns", "After", "Before", "What the log shows in it"],
        idle.map((i) => [practiceSeconds(i.start), practiceSeconds(i.seconds), grouped(i.gcds),
          typeof i.after === "string" ? i.after : "", typeof i.before === "string" ? i.before : "",
          practiceIdleInside(i)])));
    }
    return box;
  }

  // What the log shows inside an idle stretch (D1, D2), so lost time is
  // told from time you could not act: your death, a cast that failed and
  // why, debuffs put on you, a cast counted as taking no time, and a cast
  // before it whose time is not known.
  function practiceIdleNames(names, count) {
    const shownNames = listOf(names).filter((n) => typeof n === "string");
    const more = typeof count === "number" ? count - shownNames.length : 0;
    return shownNames.join(", ") + (more > 0 ? " and " + grouped(more) + " more" : "");
  }

  function practiceIdleInside(i) {
    const said = [];
    if (i.died === true) said.push("you died");
    if (listOf(i.failed).length) said.push("failed: " + practiceIdleNames(i.failed, i.failed_count));
    if (listOf(i.debuffs).length) said.push("debuffs on you: " + practiceIdleNames(i.debuffs, i.debuffs_count));
    if (typeof i.casts_inside === "number" && i.casts_inside > 0) {
      said.push(pluralWord(i.casts_inside, " cast") + " counted as taking no time");
    }
    if (i.after_no_row === true && typeof i.after === "string") said.push(i.after + " has no row in the spell table");
    return said.join("; ");
  }

  function drawPracticeSummary(report) {
    const panel = byId("practice-summary");
    const body = byId("practice-summary-body");
    const s = report.summary;
    body.replaceChildren();
    if (!s || !s.segment || report.comparison) {
      panel.hidden = true;
      return;
    }
    panel.hidden = false;
    const who = typeof s.segment.name === "string" ? ", " + s.segment.name : "";
    byId("practice-summary-title").textContent = visible(
      "Segment " + s.segment.index + ": " + practiceSeconds(s.seconds) + who);
    const base = practiceView.base;
    byId("practice-pin").hidden = Boolean(practiceView.window) ||
      Boolean(base && base.file === practiceFile(report) && base.index === s.segment.index);
    const d = s.damage || {};
    const sources = listOf(d.by_source).map((src) => [
      src.you ? "You" : src.name || src.guid, grouped(src.amount), practicePct(src.share)]);
    body.appendChild(make("p", "Damage " + grouped(d.total || 0) + ", " + s.dps + " per second" +
      (d.others_on_targets ? "; left out: " + grouped(d.others_on_targets) +
        " in other players' hits the log recorded on the same targets." : ".")));
    if (sources.length) body.appendChild(practiceTable("Damage by source", ["Source", "Damage", "Share"], sources));
    const g = s.gcd || {};
    body.appendChild(make("p", "Busy casting or on the global cooldown " + practiceSeconds(g.busy_seconds) +
      " of " + practiceSeconds(s.seconds) + " (" + practicePct(g.share) + "), " + grouped(g.pauses || 0) +
      " pauses over 3 s, longest idle " + practiceSeconds(g.longest_pause) +
      (g.no_gcd_data ? "; " + pluralWord(g.no_gcd_data, " cast") + " with no global cooldown in the spell table, " +
        "counted as none" : "") +
      (g.assumed ? ". Every cast, auto-repeat shots included, was taken as a 1.5 s global cooldown." : ".")));
    body.appendChild(practiceTimeline(s, "Timeline"));
    body.appendChild(practiceTable("Casts per spell", ["Spell", "Casts", "A minute", "Every", "Global cooldown"],
      listOf(s.spells).map((sp) => [
        sp.spell_name, grouped(sp.casts), sp.per_minute,
        sp.median_gap === null || sp.median_gap === undefined ? "" : practiceSeconds(sp.median_gap),
        sp.gcd_ms === null || sp.gcd_ms === undefined ? "none in the table" : sp.gcd_ms / 1000 + " s",
      ])));
    if (listOf(s.cooldowns).length) {
      body.appendChild(practiceTable("Cooldown use",
        ["Spell", "Cooldown", "Used", "At most", "Share", "First used at", "Late on average", "Ready and unused"],
        listOf(s.cooldowns).map((cd) => [
          cd.spell_name, cd.cooldown_ms / 1000 + " s", grouped(cd.casts), grouped(cd.possible), practicePct(cd.share),
          typeof cd.first_use === "number" ? practiceSeconds(cd.first_use) : "not used",
          typeof cd.drift === "number" ? practiceSeconds(cd.drift) : "",
          practiceSeconds(cd.ready_unused) + (typeof cd.ready_from === "number" && cd.ready_from > 0
            ? " (ready " + practiceSeconds(cd.ready_from) + " in: still running from an earlier use)" : "")])));
    }
    if (listOf(s.buffs).length) {
      body.appendChild(practiceTable("Buffs on you", ["Buff", "Up", "Share"],
        listOf(s.buffs).map((b) => [b.spell_name, practiceSeconds(b.seconds), practicePct(b.share)])));
    }
    // M25-48: your debuffs on other units, up on at least one.
    if (listOf(s.debuffs).length) {
      body.appendChild(practiceTable("Your debuffs on others (up on at least one)", ["Debuff", "Up", "Share"],
        listOf(s.debuffs).map((b) => [String(b.spell_name) + (b.on_before_log === true ? " (on before logging began)" : ""),
          practiceSeconds(b.seconds), practicePct(b.share)])));
    }
  }

  // One compared number as the page shows it: `%` a share, `s` seconds,
  // `n` a count, anything else a rate.
  function practiceShown(value, unit) {
    if (typeof value !== "number") return "none";
    if (unit === "%") return practicePct(value);
    if (unit === "s") return practiceSeconds(value);
    if (unit === "n") return grouped(Math.round(value));
    return String(Math.round(value * 10) / 10);
  }

  function practiceChange(c, unit) {
    if (typeof c.change !== "number" || c.change === 0) return "";
    const sign = c.change > 0 ? "+" : "−";
    const size = Math.abs(c.change);
    if (unit === "%") return sign + Math.round(size * 100) + " points";
    if (unit === "s") return sign + size.toFixed(1) + " s";
    if (unit === "n") return sign + grouped(Math.round(size));
    return sign + String(Math.round(size * 10) / 10);
  }

  // One row of the comparison: a marked one says "Worth a look" in its own
  // cell, so the mark is read as well as seen.
  function practiceRow(label, compared, unit) {
    const c = compared && typeof compared === "object" ? compared : {};
    const marked = c.marked === true;
    return {
      marked,
      cells: [label, practiceShown(c.base, unit), practiceShown(c.attempt, unit), practiceChange(c, unit),
        marked ? "Worth a look" : ""],
    };
  }

  function practiceCompareTable(caption, heads, rows) {
    const marked = [];
    rows.forEach((r, i) => {
      if (r.marked) marked.push(i);
    });
    return practiceTable(caption, heads, rows.map((r) => r.cells), marked);
  }

  function drawPracticeCompare(report) {
    const panel = byId("practice-compare");
    const body = byId("practice-compare-body");
    body.replaceChildren();
    const c = report.comparison;
    const s = report.summary;
    const o = report.other;
    if (!c || typeof c !== "object" || !s || !s.segment || !o || !o.segment) {
      panel.hidden = true;
      return;
    }
    panel.hidden = false;
    const file = practiceFile(report);
    const otherFile = typeof report.other_file === "string" ? report.other_file.split("/").pop() : "";
    const baseHead = "Segment " + o.segment.index + " (base" + (otherFile !== file ? ", " + otherFile : "") + ")";
    const head = "Segment " + s.segment.index;
    byId("practice-compare-title").textContent = visible(
      "Segment " + o.segment.index + " of " + otherFile + " (base) → segment " + s.segment.index + " of " + file);
    const heads = ["", visible(baseHead), visible(head), "Change", ""];
    body.appendChild(make("p", pluralWord(c.marked || 0, " difference") + " marked worth a look: a share that moved " +
      "5 points or more, a rate a tenth of the base or more and at least 0.5, a time a second or more. " +
      "Counts are compared " +
      "a minute or as a share, so segments of different lengths compare."));
    if (typeof report.builds_words === "string") body.appendChild(make("p", visible(report.builds_words)));
    body.appendChild(practiceCompareTable("Overall", heads, [
      practiceRow("Length", c.seconds, "s"),
      practiceRow("Damage a second", c.dps, "r"),
      practiceRow("Busy casting or on the global cooldown", c.gcd_busy, "%"),
      practiceRow("Pauses over 3 s a minute", c.pauses_per_minute, "r"),
      practiceRow("Longest idle", c.longest_pause, "s"),
      practiceRow("Share idle for a global cooldown or more", c.idle_share, "%"),
      practiceRow("Casts of spells with no row in the spell table (counted as taking no time)", c.no_gcd_data, "n"),
    ]));
    const spells = listOf(c.spells).filter((r) => r && typeof r === "object");
    if (spells.length) {
      body.appendChild(practiceCompareTable("Casts a minute", heads, spells.map((r) =>
        practiceRow(String(r.spell_name) + " (" + grouped(r.base_casts) + " and " + grouped(r.attempt_casts) + " casts)",
          r.per_minute, "r"))));
    }
    const cds = listOf(c.cooldowns).filter((r) => r && typeof r === "object");
    if (cds.length) {
      const rows = [];
      for (const r of cds) {
        const name = String(r.spell_name);
        rows.push(practiceRow(name + ": used of what the segment allowed", r.use, "%"));
        // Neither side cast it: no lateness, and no time ready to compare (D4).
        if (r.drift && typeof r.drift === "object") rows.push(practiceRow(name + ": late on average", r.drift, "s"));
        if (r.ready_unused && typeof r.ready_unused === "object") {
          rows.push(practiceRow(name + ": ready and unused, of the segment", r.ready_unused, "%"));
        }
      }
      body.appendChild(practiceCompareTable("Cooldowns", heads, rows));
    }
    const buffs = listOf(c.buffs).filter((r) => r && typeof r === "object");
    if (buffs.length) {
      body.appendChild(practiceCompareTable("Buffs on you", heads, buffs.map((r) =>
        practiceRow(String(r.spell_name) + (r.on_before_log === true ? " (on you when logging began)" : ""),
          r.uptime, "%"))));
    }
    body.appendChild(practiceTimeline(o, baseHead));
    body.appendChild(practiceTimeline(s, head));
  }

  function drawPracticeNotes(report) {
    const list = byId("practice-notes");
    list.replaceChildren();
    for (const note of listOf(report.notes)) {
      if (typeof note === "string") list.appendChild(make("li", visible(note)));
    }
    const missing = report.timings === "missing" && Array.isArray(report.fetch);
    byId("practice-offer").hidden = !missing;
  }

  // The base and the window, each said with the button that drops it.
  function drawPracticeBase() {
    const base = practiceView.base;
    byId("practice-base").hidden = !base;
    byId("practice-base-said").textContent = base
      ? visible("Comparing with segment " + base.index + " of " + base.file + ": choose Compare on another segment.")
      : "";
  }

  function drawPracticeWindow() {
    const w = practiceView.window;
    byId("practice-window").hidden = !w;
    if (!w) {
      byId("practice-window-said").textContent = "";
      return;
    }
    const at = (seconds) => new Date(seconds * 1000).toLocaleTimeString();
    byId("practice-window-said").textContent = visible("Showing only the match" + (w.zone ? " in " + w.zone : "") +
      " from the Live card, " + at(w.since) + " to " + at(w.until) + ", in " + w.file + ".");
  }

  // `log practice`'s refusal of a `--file` that is not a log under Logs/.
  const PRACTICE_LOG_GONE = /no combat log ['"][^\n]*['"] under Logs\//;

  // The picker forgets its log and the view what it showed: the next read
  // takes the newest log again.
  function forgetPracticeLog() {
    practiceView.filled = false;
    byId("practice-log").replaceChildren();
  }

  // A new flavor (`switchRunFlavor`): nothing of the old flavor's logs stays.
  function resetPractice() {
    practiceView.seq += 1;
    practiceView.report = null;
    practiceView.base = null;
    practiceView.window = null;
    forgetPracticeLog();
    byId("practice-segments").replaceChildren();
    byId("practice-summary").hidden = true;
    byId("practice-summary-body").replaceChildren();
    byId("practice-compare").hidden = true;
    byId("practice-compare-body").replaceChildren();
    byId("practice-notes").replaceChildren();
    byId("practice-offer").hidden = true;
    drawPracticeBase();
    drawPracticeWindow();
    practiceSay("", false);
    resetPracticeKept(); // M25-48
    if (tabShown === "practice") loadPractice(null);
  }

  // `how`: `retried` (the picked log was gone and the newest is read),
  // `compare` (compare `segment` with the base), `opening` (the Live card's
  // match: its one segment is shown at once).
  async function loadPractice(segment, how) {
    const opts = how || {};
    const seq = ++practiceView.seq;
    const params = {};
    const w = practiceView.window;
    const picked = w ? w.file : practiceView.filled ? byId("practice-log").value : "";
    if (picked) params.file = picked;
    if (w) {
      params.since = w.since;
      params.until = w.until;
    }
    if (segment) params.segment = segment;
    const base = opts.compare ? practiceView.base : null;
    if (base) {
      params.with_segment = base.index;
      params.with_file = base.file;
    }
    practiceSay(base ? "Comparing segment " + segment + " with segment " + base.index + "…"
      : segment ? "Reading segment " + segment + "…" : "Reading the combat log…", false);
    const reply = await runJson(["log", "practice"], params);
    if (seq !== practiceView.seq) return;
    const report = reply.data;
    if (reply.error || !report || !Array.isArray(report.segments)) {
      const said = String(reply.error || "");
      const gone = PRACTICE_LOG_GONE.test(said);
      if (base && gone && said.includes("'" + base.file + "'")) {
        // The log compared with is gone: nothing is compared with it now.
        practiceView.base = null;
        drawPracticeBase();
        if (practiceView.report) drawPracticeSegments(practiceView.report);
      } else if (picked && !w && !opts.retried && gone) {
        // The command says the log picked is gone (the client removed or
        // renamed it): drop the pick and read the newest, which fills the
        // picker again. Any other failure keeps the pick and is said.
        forgetPracticeLog();
        await loadPractice(null, { retried: true });
        return;
      }
      practiceSay(reply.error ? shown(reply.error) : "wowlab log practice printed something this page does not know.", true);
      return;
    }
    practiceView.report = report;
    fillPracticeLogs(report);
    drawPracticeWindow();
    drawPracticeSegments(report);
    drawPracticeSummary(report);
    drawPracticeCompare(report);
    drawPracticeNotes(report);
    drawPracticeGraded(report); // M25-48
    practiceSay("", false);
    if (opts.opening && !segment && listOf(report.segments).length === 1) {
      await loadPractice(1);
      return;
    }
    if (report.comparison) byId("practice-compare-title").focus();
    else if (segment) byId("practice-summary-title").focus();
  }

  async function fetchPracticeTimings() {
    const report = practiceView.report;
    if (!report || !Array.isArray(report.fetch) || report.fetch.length < 5) return;
    const button = byId("practice-fetch");
    button.disabled = true;
    practiceSay("Downloading the game's spell timings…", false);
    const reply = await runJson(["db2", "fetch"], { table: report.fetch[2], build: report.fetch[4] });
    button.disabled = false;
    if (reply.error) {
      practiceSay(shown(reply.error), true);
      return;
    }
    const shownSegment = report.summary && report.summary.segment ? report.summary.segment.index : null;
    await loadPractice(shownSegment, { compare: Boolean(report.comparison) });
  }

  // "Compare other segments with this one": the segment shown becomes the
  // base. Not offered for the Live card's match: `--with` is numbered as
  // the log lists without a window.
  function pinPractice() {
    const report = practiceView.report;
    const s = report && report.summary;
    if (!s || !s.segment || practiceView.window || report.comparison) return;
    practiceView.base = { file: practiceFile(report), index: s.segment.index };
    drawPracticeBase();
    drawPracticeSegments(report);
    byId("practice-pin").hidden = true;
  }

  function unpinPractice() {
    practiceView.base = null;
    drawPracticeBase();
    if (practiceView.report) drawPracticeSegments(practiceView.report);
  }

  // The Live card's match (M25-10): its log, from its start to its last
  // line, as one segment.
  function openPracticeMatch() {
    const m = liveState.match;
    if (!m || typeof m.log !== "string" || typeof m.start !== "number" || typeof m.end !== "number") return;
    practiceView.window = { file: m.log, since: m.start, until: m.end, zone: typeof m.zone === "string" ? m.zone : "" };
    drawPracticeWindow();
    showTab("practice");
    loadPractice(null, { opening: true });
  }

  byId("tab-practice").addEventListener("click", () => {
    showTab("practice");
    if (!practiceView.report) loadPractice(null);
  });
  byId("practice-read").addEventListener("click", () => {
    practiceView.window = null;
    loadPractice(null);
  });
  byId("practice-fetch").addEventListener("click", () => fetchPracticeTimings());
  byId("practice-pin").addEventListener("click", () => pinPractice());
  byId("practice-unpin").addEventListener("click", () => unpinPractice());
  byId("practice-window-clear").addEventListener("click", () => {
    practiceView.window = null;
    loadPractice(null);
  });
  byId("live-practice").addEventListener("click", () => openPracticeMatch());

  // ─── trends and goals on the Practice tab (M25-48) ───
  // `log practice-trends --json`: the practice sessions the player kept,
  // oldest first, each graded against the goals, drawn as a chart of one
  // number across sessions and a table. Keeping the segment shown (`log
  // practice-save`) and setting or removing a goal (`log practice-goal set`,
  // `remove`) go through their plan and Confirm, as the saved addresses do:
  // the page writes nothing, the CLI changes wowlab's own practice.json.
  // A segment's grades come with `log practice --segment` (`goals`).
  // Spell, buff and character names are the log's or the player's text:
  // they reach the page only as text, through `visible()`; a picker's
  // option value is its index here, never a name. The chart's shapes go
  // through the number-only SVG helpers; no name reaches them.
  const practiceKept = {
    seq: 0, // the latest plan or Confirm; an earlier reply draws nothing
    readSeq: 0, // the latest read of the trends
    loading: false,
    tried: false, // a read was started; after a failure only the tab's click reads again
    loaded: false,
    report: null, // the PracticeTrendsReport on show
    pending: null, // the plan Confirm runs: { command, params, token }
    who: [], // the character picker's names, by option index (0: all)
    choices: [], // the chart's numbers: { key, metric, spell, label, kind }
    goalMetrics: [], // the goal form's numbers, by option index
  };
  // The trend chart's drawing box, in its own units.
  const PRACTICE_TREND = { width: 1000, height: 160, left: 12, right: 12, top: 16, bottom: 24 };
  // At most this many spells of each kind are offered in the chart's picker.
  const PRACTICE_TREND_NAMES = 40;

  function keptSay(text, isError) {
    const node = byId("practice-kept-status");
    announce(node, text, Boolean(isError));
    node.classList.toggle("error", Boolean(isError));
  }

  function keptFold(text) {
    return String(text).toLowerCase();
  }

  function keptNamed(rows, spell) {
    const key = keptFold(spell);
    const row = listOf(rows).find((r) => r && typeof r.name === "string" && keptFold(r.name) === key);
    return row && typeof row.value === "number" ? row.value : null;
  }

  // The number a goal on `metric` (and `spell`) reads in a session's
  // numbers, as `wowlab log practice-trends` grades it; null when none.
  function keptValue(n, metric, spell) {
    if (!n || typeof n !== "object") return null;
    const num = (v) => (typeof v === "number" ? v : null);
    if (metric === "gcd-busy") return num(n.gcd_busy);
    if (metric === "idle") return num(n.idle_share);
    if (metric === "pauses") return num(n.pauses_per_minute);
    if (metric === "longest-pause") return num(n.longest_pause);
    if (metric === "dps") return num(n.dps);
    if (metric === "casts") return spell ? keptNamed(n.spells, spell) : num(n.casts_per_minute);
    if (!spell) return null;
    if (metric === "cooldown-use") return keptNamed(n.cooldowns, spell);
    // Your debuff of that name on other units; only without one, the buff on you.
    const debuff = keptNamed(n.debuffs, spell);
    return debuff !== null ? debuff : keptNamed(n.buffs, spell);
  }

  function keptShown(kind, value) {
    if (typeof value !== "number") return "not in this session";
    if (kind === "share") return practicePct(value);
    if (kind === "seconds") return practiceSeconds(value);
    return String(Math.round(value * 10) / 10);
  }

  // The grades `log practice --segment` gave the segment shown, and the
  // button that keeps it.
  function drawPracticeGraded(report) {
    const box = byId("practice-graded");
    box.replaceChildren();
    const s = report && report.summary;
    byId("practice-keep").hidden = !s || !s.segment || Boolean(report.comparison);
    const grades = listOf(report && report.goals).filter((g) => g && typeof g === "object");
    box.hidden = !s || grades.length === 0;
    if (!box.hidden) {
      const met = grades.filter((g) => g.met === true).length;
      box.appendChild(make("p", "Goals: " + met + " of " + grades.length + " met"));
      const list = make("ul");
      list.className = "crew-lines";
      for (const g of grades) {
        const li = make("li", visible(String(g.words || "")));
        li.classList.add(g.met === true ? "practice-goal-met" : g.met === false ? "practice-goal-missed" : "practice-goal-none");
        list.appendChild(li);
      }
      box.appendChild(list);
    }
    if (!practiceKept.tried) loadTrends();
  }

  function resetPracticeKept() {
    practiceKept.seq += 1;
    clearKeptConfirm();
    keptSay("", false);
    byId("practice-keep").hidden = true;
    byId("practice-graded").hidden = true;
    byId("practice-graded").replaceChildren();
  }

  function clearKeptConfirm() {
    practiceKept.pending = null;
    byId("practice-kept-confirm-box").hidden = true;
    byId("practice-kept-plan").textContent = "";
  }

  async function loadTrends() {
    const seq = ++practiceKept.readSeq;
    practiceKept.loading = true;
    practiceKept.tried = true;
    const reply = await runJson(["log", "practice-trends"], {});
    if (seq !== practiceKept.readSeq) return;
    practiceKept.loading = false;
    const report = reply.data;
    if (reply.error || !report || !Array.isArray(report.rows)) {
      keptSay(reply.error ? shown(reply.error) : "wowlab log practice-trends printed something this page does not know.", true);
      return;
    }
    practiceKept.loaded = true;
    practiceKept.report = report;
    fillTrendPickers(report);
    drawTrends();
    drawGoals(report);
  }

  function keptChoiceKey(metric, spell) {
    return metric + "\u0000" + (spell ? keptFold(spell) : "");
  }

  function fillTrendPickers(report) {
    const metrics = listOf(report.metrics).filter((m) => m && typeof m.metric === "string");
    // Who: all, then each character with a kept session; the pick is kept by name.
    const whoSelect = byId("practice-trends-who");
    const oldWho = practiceKept.who[Number(whoSelect.value)] || null;
    const names = listOf(report.characters).filter((c) => typeof c === "string");
    practiceKept.who = [null, ...names];
    whoSelect.replaceChildren();
    practiceKept.who.forEach((name, i) => {
      const option = make("option", name === null ? "All characters" : visible(name));
      option.value = String(i);
      whoSelect.appendChild(option);
    });
    const rows = listOf(report.rows).filter((r) => r && r.session && typeof r.session === "object");
    const last = rows.length ? rows[rows.length - 1].session.character : null;
    const keepWho = practiceKept.who.indexOf(oldWho !== null ? oldWho : last);
    whoSelect.value = String(keepWho > 0 ? keepWho : 0);
    // The chart's numbers: each that needs no spell, then by spell name.
    const chartSelect = byId("practice-trends-metric");
    const old = practiceKept.choices[Number(chartSelect.value)];
    const oldKey = old ? old.key : keptChoiceKey("gcd-busy", null);
    const byMetric = {};
    for (const m of metrics) byMetric[m.metric] = m;
    const choices = [];
    const seen = new Set();
    const add = (metric, spell, label) => {
      const m = byMetric[metric];
      const key = keptChoiceKey(metric, spell);
      if (!m || seen.has(key)) return;
      seen.add(key);
      choices.push({ key: key, metric: metric, spell: spell, label: label, kind: m.kind });
    };
    for (const m of metrics) {
      if (m.spell !== "needed") add(m.metric, null, String(m.label));
    }
    const named = (field, metric, words) => {
      const out = [];
      const have = new Set();
      for (const r of rows) {
        for (const item of listOf(r.session.numbers && r.session.numbers[field])) {
          if (!item || typeof item.name !== "string" || have.has(keptFold(item.name))) continue;
          have.add(keptFold(item.name));
          out.push(item.name);
        }
      }
      out.sort((a, b) => a.localeCompare(b));
      for (const name of out.slice(0, PRACTICE_TREND_NAMES)) add(metric, name, name + " " + words);
    };
    named("debuffs", "uptime", "uptime on at least one");
    named("buffs", "uptime", "uptime on you");
    named("cooldowns", "cooldown-use", "cooldown use");
    named("spells", "casts", "cast rate, a minute");
    practiceKept.choices = choices;
    chartSelect.replaceChildren();
    choices.forEach((c, i) => {
      const option = make("option", visible(c.label));
      option.value = String(i);
      chartSelect.appendChild(option);
    });
    const at = choices.findIndex((c) => c.key === oldKey);
    chartSelect.value = String(at >= 0 ? at : 0);
    // The goal form: every number a goal may be set on.
    const goalSelect = byId("practice-goal-metric");
    const oldGoal = practiceKept.goalMetrics[Number(goalSelect.value)];
    practiceKept.goalMetrics = metrics;
    goalSelect.replaceChildren();
    metrics.forEach((m, i) => {
      const option = make("option", visible(String(m.label)) + (m.spell === "needed" ? " (name it)" : ""));
      option.value = String(i);
      goalSelect.appendChild(option);
    });
    const goalAt = oldGoal ? metrics.findIndex((m) => m.metric === oldGoal.metric) : 0;
    goalSelect.value = String(goalAt >= 0 ? goalAt : 0);
    drawGoalSpell();
  }

  // The spell field takes a name only where the number is a spell's.
  function drawGoalSpell() {
    const m = practiceKept.goalMetrics[Number(byId("practice-goal-metric").value)];
    byId("practice-goal-spell").disabled = !m || m.spell === "none";
  }

  // The goal on the chart's number, if one is set.
  function keptGoalFor(choice) {
    const goals = listOf(practiceKept.report && practiceKept.report.goals);
    return goals.find((g) => g && g.metric === choice.metric &&
      keptChoiceKey(g.metric, typeof g.spell === "string" ? g.spell : null) === choice.key) || null;
  }

  function drawTrends() {
    const report = practiceKept.report;
    const chartBox = byId("practice-trends-chart");
    const tableBox = byId("practice-trends-table");
    chartBox.replaceChildren();
    tableBox.replaceChildren();
    if (!report) return;
    const who = practiceKept.who[Number(byId("practice-trends-who").value)] || null;
    const rows = listOf(report.rows).filter((r) => r && r.session && typeof r.session === "object" &&
      (who === null || r.session.character === who));
    if (!rows.length) {
      tableBox.appendChild(make("p", "No kept sessions yet: show a segment, then choose Keep this segment for trends."));
      return;
    }
    const choice = practiceKept.choices[Number(byId("practice-trends-metric").value)] || null;
    if (!choice) return;
    const values = rows.map((r) => keptValue(r.session.numbers, choice.metric, choice.spell));
    const goal = keptGoalFor(choice);
    chartBox.appendChild(practiceTrendChart(values, choice, goal));
    if (goal) {
      chartBox.appendChild(make("p", "The dashed line is your goal: " +
        (keptGoalSide(choice) === "at_most" ? "at most " : "at least ") + keptShown(choice.kind, goal.target) + "."));
    }
    const goalCount = listOf(report.goals).length;
    tableBox.appendChild(practiceTable("Kept sessions",
      ["#", "When", "Label", "Who", visible(choice.label), "Goals met"],
      rows.map((r, i) => {
        const s = r.session;
        const met = listOf(r.grades).length ? grouped(r.met || 0) + " of " + grouped(listOf(r.grades).length) : goalCount ? "" : "no goals";
        const timed = s.numbers && s.numbers.assumed === true ? " (timings assumed)" : "";
        return [String(s.id), visible(String(s.start || "")) + timed, visible(String(s.label || "")),
          visible(String(s.character || "")), keptShown(choice.kind, values[i]), met];
      })));
    if (rows.some((r) => r.session.numbers && r.session.numbers.assumed === true)) {
      tableBox.appendChild(make("p", "Busy and idle compare only between sessions timed the same way: " +
        "a session marked timings assumed took every cast as a 1.5 s global cooldown, without the game's spell table."));
    }
  }

  function keptGoalSide(choice) {
    const metric = practiceKept.goalMetrics.find((m) => m.metric === choice.metric);
    return metric ? metric.direction : "at_least";
  }

  // One number across the sessions: a line through the sessions that have
  // it, a dot on each, and the goal as a dashed line. Shares run from 0 to
  // 100%; any other number from 0 to a tenth past the largest.
  function practiceTrendChart(values, choice, goal) {
    const k = PRACTICE_TREND;
    const box = make("div");
    box.className = "practice-timeline";
    const chart = svgChart(k.width, k.height);
    const known = values.filter((v) => typeof v === "number" && Number.isFinite(v));
    const target = goal && typeof goal.target === "number" ? goal.target : null;
    let top = choice.kind === "share" ? 1 : Math.max(0, ...known, target === null ? 0 : target) * 1.1;
    if (!(top > 0)) top = 1;
    const x = (i) => values.length < 2 ? k.width / 2 : k.left + (i * (k.width - k.left - k.right)) / (values.length - 1);
    const y = (v) => k.top + (1 - Math.min(1, Math.max(0, v / top))) * (k.height - k.top - k.bottom);
    svgLine(chart, [[k.left, y(0)], [k.width - k.right, y(0)]], "practice-trend-axis");
    if (target !== null) svgLine(chart, [[k.left, y(target)], [k.width - k.right, y(target)]], "practice-goal-line");
    const points = [];
    values.forEach((v, i) => {
      if (typeof v === "number" && Number.isFinite(v)) points.push([x(i), y(v)]);
    });
    if (points.length > 1) svgLine(chart, points, "practice-trend-line");
    for (const [px, py] of points) svgDot(chart, px, py, 5, "practice-trend-dot");
    svgLabel(chart, k.left, k.height - 4, "0", "practice-tick");
    svgLabel(chart, k.width - k.right, k.top - 4, keptShown(choice.kind, top), "practice-tick-end");
    box.appendChild(chart);
    return box;
  }

  function drawGoals(report) {
    const list = byId("practice-goal-list");
    list.replaceChildren();
    const goals = listOf(report.goals);
    const words = listOf(report.goal_words);
    if (!goals.length) {
      list.appendChild(make("li", "No goals yet: set one below."));
      return;
    }
    goals.forEach((g, i) => {
      if (!g || typeof g.metric !== "string") return;
      const li = make("li", visible(typeof words[i] === "string" ? words[i] : g.metric) + " ");
      const remove = make("button", "Remove");
      remove.type = "button";
      remove.addEventListener("click", () => {
        const params = { metric: g.metric };
        if (typeof g.spell === "string") params.spell = g.spell;
        keptPlan(["log", "practice-goal", "remove"], params);
      });
      li.appendChild(remove);
      list.appendChild(li);
    });
  }

  // A plan run (`--dry-run --json`): its lines and Confirm, or why not.
  async function keptPlan(command, params) {
    const seq = ++practiceKept.seq;
    clearKeptConfirm();
    keptSay("Working out what would change…", false);
    const sent = withFlavor(command, params);
    const reply = await postRun({ command: command, params: sent });
    if (seq !== practiceKept.seq) return;
    if (reply.error) {
      keptSay(shown(reply.error), true);
      return;
    }
    const result = reply.result;
    const offer = result.confirm && result.confirm.stage === "plan" ? result.confirm : null;
    const token = offer && typeof offer.token === "string" && offer.token ? offer.token : null;
    let report = null;
    try {
      report = JSON.parse(result.stdout);
    } catch (_) {
      // no report: the command's own words say why
    }
    const lines = report && Array.isArray(report.plan_lines) ? report.plan_lines.filter((l) => typeof l === "string") : [];
    if (!token || !report || report.changed !== true) {
      const nothing = result.exit_code === 0 && Boolean(report) && report.changed === false;
      const text = String(result.stderr || "").trim();
      keptSay(nothing ? visible(lines[0] || "Nothing would change.") : text ? shown(text) : "This change could not be planned.", !nothing);
      return;
    }
    practiceKept.pending = { command: command, params: sent, token: token };
    byId("practice-kept-plan").textContent = lines.map(visible).join("\n");
    byId("practice-kept-confirm").disabled = false;
    byId("practice-kept-confirm-box").hidden = false;
    keptSay("", false);
  }

  async function keptConfirm() {
    const plan = practiceKept.pending;
    if (plan === null) return;
    practiceKept.pending = null;
    const seq = ++practiceKept.seq;
    byId("practice-kept-confirm").disabled = true;
    keptSay("Saving…", false);
    const reply = await postRun({ command: plan.command, params: plan.params, confirm: plan.token });
    if (seq !== practiceKept.seq) return;
    byId("practice-kept-confirm-box").hidden = true;
    if (reply.error) {
      keptSay(shown(reply.error), true);
      return;
    }
    const result = reply.result;
    let report = null;
    try {
      report = JSON.parse(result.stdout);
    } catch (_) {
      // no report: a refusal, said below
    }
    if (result.exit_code !== 0 || !report || report.dry_run !== false) {
      const text = String(result.stderr || "").trim();
      keptSay(text ? shown(text) : "The change was not made.", true);
      return;
    }
    const goal = plan.command[1] === "practice-goal";
    keptSay(!goal ? "Kept." : plan.command[2] === "set" ? "Goal set." : "Goal removed.", false);
    await loadTrends();
    // A goal changed: the segment shown is graded again.
    const shownReport = practiceView.report;
    const s = shownReport && shownReport.summary;
    if (goal && s && s.segment && !shownReport.comparison) await loadPractice(s.segment.index);
  }

  function keepPracticeSegment() {
    const report = practiceView.report;
    const s = report && report.summary;
    if (!s || !s.segment || report.comparison) return;
    const params = { file: practiceFile(report), segment: s.segment.index };
    if (typeof report.since === "number") params.since = report.since;
    if (typeof report.until === "number") params.until = report.until;
    keptPlan(["log", "practice-save"], params);
  }

  function setPracticeGoal() {
    const m = practiceKept.goalMetrics[Number(byId("practice-goal-metric").value)];
    const target = byId("practice-goal-target").value.trim();
    const spell = byId("practice-goal-spell").value.trim();
    if (!m) return;
    if (!target) {
      keptSay("Type a target first, such as 95%.", true);
      return;
    }
    if (m.spell === "needed" && !spell) {
      keptSay("Name the spell, buff or debuff first.", true);
      return;
    }
    const params = { metric: m.metric, target: target };
    if (spell && m.spell !== "none") params.spell = spell;
    keptPlan(["log", "practice-goal", "set"], params);
  }

  byId("tab-practice").addEventListener("click", () => {
    if (!practiceKept.loaded && !practiceKept.loading) loadTrends();
  });
  byId("practice-keep").addEventListener("click", () => keepPracticeSegment());
  byId("practice-goal-set").addEventListener("click", () => setPracticeGoal());
  byId("practice-goal-metric").addEventListener("change", () => drawGoalSpell());
  byId("practice-trends-who").addEventListener("change", () => drawTrends());
  byId("practice-trends-metric").addEventListener("change", () => drawTrends());
  byId("practice-kept-confirm").addEventListener("click", () => keptConfirm());
  byId("practice-kept-cancel").addEventListener("click", () => {
    practiceKept.seq += 1;
    clearKeptConfirm();
    keptSay("Nothing was changed.", false);
  });

  // ─── economy (M25-35) ───
  // Your own auction-house price history. Opening the tab runs `market sync`
  // (Auctionator's saved prices into wowlab's own history, under its data
  // folder) and then `market history` (the items whose newest day was a
  // sudden move); a row's Chart, or an item typed, runs `market history`
  // with that item. Neither run takes a path. Item keys and realm names are
  // Auctionator's text: they reach the page only as text, through
  // `visible()`; the chart's shapes go through the number-only SVG helpers.
  const economyView = {
    seq: 0, // the latest sync or list read; an earlier one draws nothing
    itemSeq: 0, // the latest item read
    synced: false, // a sync ran since the tab was first shown (or the flavor changed)
  };
  SECTIONS.characters.push("economy");
  TABS.push("economy");
  VIEWS.push("economy");

  const ECONOMY_CHART = { width: 360, height: 120, left: 10, right: 10, top: 10, bottom: 16 };
  const ECONOMY_MOVES = { up: "up", down: "down" };

  function economySay(text, isError) {
    const node = byId("economy-status");
    announce(node, text, Boolean(isError));
    node.classList.toggle("error", Boolean(isError));
  }

  const economyNum = (v) => (typeof v === "number" && Number.isFinite(v) ? v : null);

  // Copper as gold, silver and copper, the command line's rule too: gold
  // with thousands separators, and a zero silver or copper left out when a
  // larger coin is shown ("1,234g 5c", "4s", "0c").
  function money(copper) {
    const n = economyNum(copper);
    if (n === null || n < 0) return NOT_RECORDED;
    const c = Math.floor(n);
    const gold = Math.floor(c / 10000);
    const silver = Math.floor((c % 10000) / 100);
    const cop = c % 100;
    const parts = gold ? [grouped(gold) + "g"] : [];
    if (silver) parts.push(silver + "s");
    if (cop || parts.length === 0) parts.push(cop + "c");
    return parts.join(" ");
  }

  // What an item key names, in words; the key's own text through `visible()`.
  function economyItem(item) {
    const id = economyNum(item.item_id);
    const key = typeof item.key === "string" ? item.key : "";
    if (item.kind === "item" && id !== null) return "item " + id;
    if (item.kind === "pet" && id !== null) return "pet species " + id;
    const parts = key.split(":");
    if (item.kind === "gear" && id !== null) return "item " + id + ", item level " + visible(parts[2] || "");
    if (item.kind === "gear_suffix" && id !== null) return "item " + id + ", " + visible(parts.slice(2).join(":"));
    return visible(key);
  }

  function economyMove(move) {
    return Object.prototype.hasOwnProperty.call(ECONOMY_MOVES, move) ? ECONOMY_MOVES[move] : "";
  }

  function drawEconomyNotes(notes) {
    const list = Array.isArray(notes) ? notes.filter((n) => typeof n === "string") : [];
    byId("economy-notes").replaceChildren(...list.map((n) => make("li", visible(n))));
  }

  // What a realm's data held that was not read as it stood, the counts
  // above zero only, as `market sync` writes it; "" when every count is zero.
  function economyProblems(r) {
    const parts = [
      [r.skipped_items, " item", "not read"],
      [r.skipped_days, " day", "not read"],
      [r.days_without_high, " day", "with a low or a count but no high price, left out"],
      [r.rounded, " price", "rounded down to copper"],
      [r.unknown_fields, " record field", "wowlab does not read"],
    ].filter(([n]) => (economyNum(n) || 0) > 0).map(([n, noun, what]) => pluralWord(n, noun) + " " + what);
    return parts.length ? visible(String(r.realm)) + ": " + parts.join(", ") + "." : "";
  }

  function drawSynced(report) {
    const lines = [];
    const files = Array.isArray(report.files) ? report.files : [];
    if (files.length === 0) {
      lines.push("No Auctionator price data in this game version yet. Scan at the auction house with Auctionator, then log out or type /reload.");
    }
    for (const f of files) {
      if (!f || typeof f !== "object") continue;
      if (typeof f.error === "string") {
        lines.push("Auctionator's file could not be read: " + visible(f.error));
        continue;
      }
      const realms = Array.isArray(f.realms) ? f.realms : [];
      if (realms.length === 0) lines.push("Auctionator's file holds no realm's prices yet.");
      for (const r of realms) {
        if (!r || typeof r !== "object") continue;
        lines.push(
          visible(String(r.realm)) + ": " + pluralWord(economyNum(r.items) || 0, " item") + " and " +
          pluralWord(economyNum(r.rows) || 0, " day") + " of prices read, " + grouped(economyNum(r.rows_added) || 0) +
          " new; the history keeps " + pluralWord(economyNum(r.rows_total) || 0, " day") + " of " +
          pluralWord(economyNum(r.items_total) || 0, " item") + ".");
        const problems = economyProblems(r);
        if (problems) lines.push(problems);
      }
    }
    for (const w of Array.isArray(report.warnings) ? report.warnings : []) {
      if (typeof w === "string") lines.push(visible(w));
    }
    byId("economy-synced").replaceChildren(...lines.map((l) => make("li", l)));
  }

  function economyTable(caption, heads, rows) {
    const table = make("table");
    table.appendChild(make("caption", caption));
    const head = make("tr");
    for (const text of heads) head.appendChild(make("th", text));
    const thead = make("thead");
    thead.appendChild(head);
    table.appendChild(thead);
    const body = make("tbody");
    for (const cells of rows) {
      const tr = make("tr");
      for (const cell of cells) {
        const td = make("td");
        if (cell !== null && typeof cell === "object") td.appendChild(cell);
        else td.textContent = String(cell);
        tr.appendChild(td);
      }
      body.appendChild(tr);
    }
    table.appendChild(body);
    return table;
  }

  function bookName(book) {
    return visible(String(book.realm)) + " (" + visible(String(book.account)) + ")";
  }

  function drawMoves(report) {
    const box = byId("economy-moves");
    const books = Array.isArray(report.books) ? report.books.filter((b) => b && typeof b === "object") : [];
    if (books.length === 0) {
      box.replaceChildren(make("p", "No price history yet. Scan at the auction house with Auctionator, then log out or type /reload, and open this tab again."));
      return;
    }
    const parts = [];
    for (const book of books) {
      const items = Array.isArray(book.items) ? book.items.filter((i) => i && typeof i === "object") : [];
      const newest = typeof book.newest_date === "string" ? book.newest_date : NOT_RECORDED;
      const caption = bookName(book) + ": " + pluralWord(economyNum(book.items_total) || 0, " item") +
        ", newest day " + visible(newest);
      if (items.length === 0) {
        parts.push(make("p", caption + ". No item moved suddenly on its newest day."));
        continue;
      }
      const rows = items.map((item) => {
        const points = Array.isArray(item.points) ? item.points : [];
        const last = points.length ? points[points.length - 1] : {};
        const chart = make("button", "Chart");
        chart.type = "button";
        chart.classList.add("economy-chart-open");
        chart.addEventListener("click", () => showEconomyItem(item.key, book));
        return [
          economyItem(item),
          typeof last.date === "string" ? visible(last.date) : NOT_RECORDED,
          money(last.low),
          economyNum(item.median) === null ? NOT_RECORDED : money(Math.round(item.median)),
          economyMove(item.move),
          chart,
        ];
      });
      parts.push(economyTable(caption + ". Sudden moves on the newest day, largest first", ["Item", "Day", "Low", "Usual low", "Moved", ""], rows));
    }
    box.replaceChildren(...parts);
  }

  function drawEconomyChart(points) {
    const k = ECONOMY_CHART;
    const days = points.map((p) => economyNum(p.day));
    const values = points.flatMap((p) => [economyNum(p.low), economyNum(p.high)]).filter((v) => v !== null);
    const box = byId("economy-chart");
    if (points.length === 0 || values.length === 0 || days.some((d) => d === null)) {
      box.replaceChildren();
      return;
    }
    const first = days[0];
    const span = Math.max(1, days[days.length - 1] - first);
    const top = Math.max(...values);
    const bottom = Math.min(...values);
    const range = Math.max(1, top - bottom);
    const x = (d) => k.left + ((d - first) / span) * (k.width - k.left - k.right);
    const y = (v) => k.top + (1 - (v - bottom) / range) * (k.height - k.top - k.bottom);
    const chart = svgChart(k.width, k.height);
    svgLine(chart, [[k.left, k.height - k.bottom], [k.width - k.right, k.height - k.bottom]], "history-axis");
    const at = (field) => points.filter((p) => economyNum(p[field]) !== null).map((p) => [x(p.day), y(p[field])]);
    svgLine(chart, at("high"), "economy-high");
    svgLine(chart, at("low"), "history-line");
    for (const p of points) {
      if (economyMove(p.move) && economyNum(p.low) !== null) svgDot(chart, x(p.day), y(p.low), 3.5, "economy-move");
    }
    box.replaceChildren(chart);
  }

  async function showEconomyItem(key, book) {
    if (typeof key !== "string" || key === "") return;
    const seq = ++economyView.itemSeq;
    const params = { items: [key] };
    if (book) {
      params.account = String(book.account);
      params.realm = String(book.realm);
    }
    economySay("Reading the history of " + visible(key) + "…", false);
    const reply = await runJson(["market", "history"], params);
    if (seq !== economyView.itemSeq) return;
    const report = reply.data;
    if (reply.error || !report || !Array.isArray(report.books)) {
      economySay(reply.error || "wowlab market history did not print a report.", true);
      return;
    }
    let found = null;
    let where = null;
    for (const b of report.books) {
      const items = b && Array.isArray(b.items) ? b.items : [];
      if (items.length && !found) {
        found = items[0];
        where = b;
      }
    }
    const panel = byId("economy-item-panel");
    if (!found) {
      panel.hidden = true;
      economySay("Not in the price history: " + visible(key) + ".", false);
      return;
    }
    economySay("", false);
    const points = Array.isArray(found.points) ? found.points.filter((p) => p && typeof p === "object") : [];
    byId("economy-item-title").textContent = economyItem(found) + " in " + bookName(where) + ": " +
      pluralWord(economyNum(found.days_kept) || 0, " day") + " kept";
    drawEconomyChart(points);
    const rows = points.slice().reverse().map((p) => [
      typeof p.date === "string" ? visible(p.date) : NOT_RECORDED,
      money(p.low),
      money(p.high),
      economyNum(p.available) === null ? NOT_RECORDED : grouped(p.available),
      economyMove(p.move),
    ]);
    byId("economy-days").replaceChildren(economyTable("Each day, newest first", ["Day", "Low", "High", "On sale", "Moved"], rows));
    panel.hidden = false;
  }

  async function loadMoves(seq) {
    const reply = await runJson(["market", "history"], {});
    if (seq !== economyView.seq) return;
    const report = reply.data;
    if (reply.error || !report || !Array.isArray(report.books)) {
      economySay(reply.error || "wowlab market history did not print a report.", true);
      return;
    }
    drawMoves(report);
    drawEconomyNotes(report.notes);
  }

  async function syncMarket() {
    const seq = ++economyView.seq;
    economyView.synced = true;
    economySay("Copying Auctionator's prices…", false);
    const reply = await runJson(["market", "sync"], {}, true);
    if (seq !== economyView.seq) return;
    if (reply.data && Array.isArray(reply.data.files)) drawSynced(reply.data);
    if (reply.error) economySay(reply.error, true);
    else economySay("", false);
    await loadMoves(seq);
  }

  // A new flavor: its own Auctionator file and history.
  function resetEconomy() {
    economyView.seq += 1;
    economyView.itemSeq += 1;
    economyView.synced = false;
    byId("economy-synced").replaceChildren();
    byId("economy-moves").replaceChildren();
    byId("economy-item-panel").hidden = true;
    byId("economy-chart").replaceChildren();
    byId("economy-days").replaceChildren();
    economySay("", false);
    if (tabShown === "economy") syncMarket();
  }

  byId("tab-economy").addEventListener("click", () => {
    showTab("economy");
    if (!economyView.synced) syncMarket();
  });
  byId("economy-sync").addEventListener("click", () => syncMarket());
  byId("economy-show").addEventListener("click", () => {
    const key = byId("economy-item").value.trim();
    if (key === "") {
      economySay("Type an item number or an Auctionator key, such as 2589 or p:39.", false);
      return;
    }
    showEconomyItem(key, null);
  });

  load();
})();
