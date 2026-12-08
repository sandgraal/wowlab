---
paths:
  - "lab/**"
  - "scripts/lab_capture.py"
---

# Lab code

Spec: `docs/LAB_PLAN.md`. Formats: `docs/LAB_FORMATS.md`. Paths: `docs/LAB_FILE_MAP.md`. ADRs: ADR-0019 to ADR-0036. This is the working summary of the hard invariants in `AGENTS.md`; that file wins.

- **Reads never write (L1).** Every module except `guard` opens the install read-only. No temp, cache or lock files inside an install. Caches and the snapshot store live under `platformdirs.user_data_path("wowlab")`.
- **One write gate (L2, ADR-0021).** Only `wowlab_core/guard.py` writes inside an install. If your ticket seems to need a write anywhere else, stop and report.
- **No Lua execution (L3).** Lua-syntax files are data. No interpreter, no `load`, no third-party evaluating parser.
- **Lossless (L4).** Keep order, raw number text, unknown lines, unknown directives, unknown columns. `serialize(parse(x)) == x` on every real fixture.
- **Build-keyed game data (L5).** Never overwrite a cached table for a build.
- **No flavor constants (L6).** `_retail_`, `_classic_beta_`, product codes, interface and build numbers come from discovery. Tests may name them; library code may not.
- **Scope (L7, ADR-0023).** No process memory, injection, packets, input automation, `Data/` or executable edits. `psutil` is for listing processes and nothing else. No `ctypes`/FFI aimed at the client. The one permitted FFI site is `ui/_winjob.py` (Windows Job Object for the server's own child runs; owner ruling under ADR-0029, 2026-10-16); any other needs a new owner decision.
- **Real fixtures (L8).** External-format parsers are graded on real captures with an index row. Constructed inputs only for hostile and boundary cases, labelled `constructed` in the test id. Tests never require a real install to be present and never write to one.
- **Local-only (ADR-0019).** Nothing read from an install leaves the machine. The network clients are `gamedata` (the game-data source; `lookup --fetch` goes through it), `bnet` (Blizzard's API, only on the player's command with their own API client, ADR-0040, M22-11), `artsgdb` (SteamGridDB, with the player's own key, ADR-0041) and `addonfetch`/`addongithub` (addon hosts on the player's click, ADR-0043, M25-24) and `addonarchive` (an addon's release archive, on the player's confirmed install or update, ADR-0043, M25-25). `wowlab mcp` (ADR-0049) opens no socket: it answers the player's own Claude Code on stdio. No telemetry, no upload. One exception, accepted in ADR-0032 (2026-10-18) and not yet built: `wowlab char advise --send`, opt-in, the player's own key, redacted and shown before sending; nothing else may send install data anywhere. Releases are tagged GitHub releases built by `.github/workflows/release.yml` and published only by the owner (ADR-0031, M13-03). They carry the wheel, the sdist and `SHA256SUMS`. The macOS app and the Windows binary are withdrawn (owner decision, ADR-0031 and ADR-0038 amendments of 2026-11-30), and M22-31 removes their builds and PyInstaller; until it lands, `release.yml` still builds the Mac app. The Windows suite stays paused (ADR-0031 amendment of 2026-11-24, M22-24). The same wheel is published to PyPI by trusted publishing from the `release` environment (ADR-0031 amendment of 2026-10-21; built 2026-11-13, M16-32; live on PyPI since v0.2.1 (first upload 2026-11-14), the owner approving the `release` environment for each run). No installer, no auto-update, no signing, no frozen build.
- **Layout.** `lab/core/` is the distribution `wowlab` (import `wowlab_core`; it was `wowlab-core` up to v0.1.0, ADR-0020 amendment of 2026-11-13); later apps are `lab/<app>/` and depend on it, never the reverse. Runtime dependencies stay on the `docs/LAB_PLAN.md` §6 list unless the PR body says why.
- **Waves (ADR-0024).** `docs/LAB_IDEAS.md` is a menu. Build tickets, not ideas.
- Items marked **[verify]** in the format reference are unconfirmed. A fixture that contradicts the reference wins: follow the fixture, add a dated amendment, and say so in your report.
