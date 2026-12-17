@AGENTS.md

# Claude Code notes

The constitution above is tool-agnostic. This file adds what is specific to
Claude Code in this repository.

## Entry points

- `/conduct milestone M10` — the conductor loop (frontier, dispatch, route,
  merge) for the current wave. Also `/conduct next` or `/conduct M10-08 M10-09`.
- `/start-ticket M10-04`, `/ship` — what agents run at the start and end of a ticket.
- `/adr new "…"`, `/adr amend 0022 "…"` — decisions, always `Proposed`.

## Harness

- Agents: `.claude/agents/{implementer,test-writer,code-reviewer,domain-reviewer,security-reviewer,pr-shepherd}.md`.
  Dispatch with `isolation: "worktree"` and `run_in_background: true`.
- Rules: `.claude/rules/*.md` load by path (`paths:` frontmatter) when a
  matching file is opened.
- Hooks: registered in `.claude/settings.json`, scripts in `.claude/hooks/`,
  tests in `tests/harness/`. They run on the system `python3` (3.9+) and
  must stay stdlib-only.
  - `guard_bash.py` blocks `--no-verify`, bare force-push, pushes to main,
    `--admin`, destructive `rm`, and `pkill`/`killall` (they hit other
    worktrees' processes). It also blocks shell writes into `.claude/`,
    `AGENTS.md` and `CLAUDE.md` for everyone, and into the backlog and ADRs
    for subagents only.
  - `protect_paths.py` keeps `LICENSE` read-only, confines subagents away
    from the harness, and confines `code-reviewer` to new files under
    `tests/review/`.
  - `format_python.py` keeps `.py` files ruff-clean.
  - `session_start.py` prints the ticket frontier.
  - `precommit_gate.py` is unregistered: pre-commit's ruff and `make lint`
    are the gate.
- CI wait: `python3 scripts/wait_checks.py <sha>` blocks and prints a short
  summary. Use it instead of any poll loop.
- Worktrees live under `.claude/worktrees/` (gitignored).
  `.worktreeinclude` copies `.env` into each; never `.venv`.
- Personal overrides: `.claude/settings.local.json` (gitignored). Machine
  notes: `CLAUDE.local.md` (gitignored; see `docs/SETUP.md` for a template).

## Models

Owner rule (2026-12-14): use the cheapest model that does the job reliably.
Three tiers:

1. **Haiku 5.5 (`haiku`): grunt work.** Searching and exploring the code,
   summarising files, boilerplate, mock data, JSON, repetitive CSS,
   formatting, and simple single-file mechanical edits or tests. Keep its
   prompts small. `pr-shepherd` runs on Haiku and reports a hard rebase or
   a code judgment back for a Sonnet re-dispatch.
2. **Sonnet 5.5 (`sonnet`): the default.** This covers the session, the
   conductor, `implementer`, `test-writer` and `domain-reviewer`, and so
   feature code, parsers, UI, bug fixes, refactors of 1 to 3 files, and
   docs.
3. **Opus 5.5 (`claude-opus-5-5`): the gates and escalations.**
   - It is pinned on `code-reviewer`, the merge gate the shepherd merges on.
     For a docs-only or tests-only branch the conductor passes
     `model: "sonnet"` instead.
   - It is pinned on `security-reviewer`, which is dispatched only for
     guard, luadata, process, sync and the companion, capture and workflows.

   The conductor also passes `model: "opus"` to `Agent` for:
   - an `implementer` or `test-writer` on `guard.py`, `luadata.py` or
     `proposal.py`;
   - a multi-file architectural change with heavy cross-file dependencies;
   - a second attempt after a Sonnet agent fails or loops twice on the same
     issue.

   The `Agent` tool takes only aliases, so `opus` is the one way to
   escalate. It resolves to the newest Opus, which is Opus 5.5 today. If a
   dispatch reports any other Opus, stop and tell the owner. Do not use
   other Opus versions, Fable 5 or Fable 5.2 unless the owner asks for them.

Dispatch rules:
- For a search or exploration, use the built-in `Explore` agent with
  `model: "haiku"`, or do it yourself with grep. Never send an unpinned
  `general-purpose` agent: it inherits the session model.
- Before a heavy task, if the session model is overkill or too weak for it,
  stop and tell the owner which `/model` to switch to. Opus is overkill for
  routine UI or docs tweaks. Sonnet is too weak when it is looping on a deep
  bug.
- Read only the files or line ranges a task needs. Do not re-read a file
  that has not changed.

No GitHub workflow runs Claude, and
`tests/repo/test_no_claude_in_workflows.py` keeps it that way.

Context window: every turn resends the whole context, so a session's cost
per turn grows with its size.
- **Use the standard window, the session included.** For a long `/conduct`
  wave, where compaction would lose routing state mid-wave, the owner may
  switch to `/model sonnet[1m]`. Otherwise `/compact` between tickets.
- **Agents read slices.** The top-level `docs/` run to about 160K tokens,
  and `LAB_PLAN.md` is the largest. An agent reads the sections its ticket
  names and greps the rest.
- **Never read a fixture whole.** The fixture corpus is larger than all of
  `docs/`.
- **An agent that keeps compacting mid-ticket** means the ticket should be
  split. Do not give it the 1M window.

`scripts/check_frontmatter.py` accepts only `inherit`, `sonnet`, `haiku` and
`claude-opus-5-5` as an agent's model. The frontmatter decides an agent's
model.
The only `model` overrides passed to `Agent` are the ones listed above: the
Opus escalations, the Sonnet reviewer on docs-only or tests-only branches,
and the Haiku `Explore` searches.

## Known hook gaps

The shell guard inspects redirects, `tee`, `sed -i`, `cp`, `mv`, and
`install`. Writes from inside `python -c`, a heredoc-fed interpreter, or an
editor are not inspected. The Edit/Write path is fully guarded; use it.

The guard also blocks `git rm` under `.claude/` for everyone, the conductor
included. Deleting a harness file is an owner action in a terminal.

The guard follows `cd`, expands `$HOME` and `$PWD`, and refuses a plain
`HOME=`, `PWD=`, `OLDPWD=` or `CDPATH=` assignment. It does not catch
every roundabout way of moving the directory or changing `HOME`. Known and
left open: `HOME+=…`, `export -- HOME=…`,
`declare`/`typeset`/`readonly`/`read`/`printf -v` setting `HOME`, `builtin
export HOME=…`, zsh's `cdpath=…`, `shopt -s cdable_vars` and `setopt
cdablevars`, `source /dev/stdin` fed a `cd`, and a `trap '… cd …' DEBUG`.
None is an accident; an agent using one is evading the guard on purpose.
