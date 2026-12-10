# M26 web companion handoff

Owner direction, 2026-12-10. Finish M25 as the local release. M26 adds a web companion for WoW Forever. Players can continue using the local application independently, including on existing installs and with previously saved data. Organize the website around player tasks and bring capabilities to it incrementally.

The first web workflow is finding a published character by name and realm, opening its latest profile, and sharing either that profile or a snapshot of a particular build. Later workflows include mapping active quests and recommending destinations and rewards, identifying an open-world attacker and comparing gear after a fight (before logout when the log permits), and coaching based on the player's recorded setup. Prefer API images where Forever coverage permits. Keep the existing local art sources available. Specify hosted storage, publication choices and transfers in the architecture decisions before connecting the local app to the service.

### How to verify continuity

1. At the M25 release tag, retain the generated [CLI and local UI inventory](../UI_PARITY.md) as the comparison point. Supplement it with the workflows it cannot enumerate, including in-game addon commands and captures, UI-only views, library and MCP interfaces, and existing saved-data formats. Carry forward unfinished tickets and their dependencies by ID so later work can use them.
2. For each capability affected by M26, record how a player reaches it today, how they will reach it after the change, and the check that exercises it. A feature waiting for a web view keeps its working local entry point. Group related views freely while preserving access to their actions, options and data.
3. Exercise upgrades using copies of existing player data. Cover reading older addon records, character and encounter history, profiles, snapshots and journals. Verify a pre-upgrade backup can still be restored and a journaled change undone on a fixture install. Keep install writes behind the existing local guard.
4. Run the existing regression and UI parity checks on the changed tree. Exercise affected local workflows with the hosted service disconnected and without a web account. For each new web counterpart, compare its results with the local implementation on the same inputs, accounting for source and observation time. Reuse the existing readers and comparison logic wherever the inputs agree.

The release review records the M25 baseline revision, the checks performed, any outstanding live checks, and the local route for each capability still awaiting a web view.

## Starting work in a fresh session

Read the current M25 backlog and release handoff first. Use the final M25 tag for continuity checks once it exists. The planning checkout was at 1fa3401, while M25 was still in progress.

Start with a Forever character lookup by region, realm and name. Check what Blizzard actually returns for gear, talents, portraits and item images. Record timestamps, missing fields and the player experience when no profile is available. Use the existing profile client and slot comparison in `lab/core/src/wowlab_core/bnet.py` and `geardiff.py` as references. The first browser acceptance check is for a friend to open both a latest-profile link and a dated build link without installing wowlab.

Then resolve the data gaps for the next workflows. The QuestieDB reader provides reference locations. Verify how to capture the character's active quests and progress. For open-world encounters, measure the delay between a fight and a readable combat-log event on Forever. Check `worldpvp.py` and `live.py` for the existing readers. Label opponent gear with its observation time. For coaching, begin with a specific finding such as a missing spell binding or a broken macro, show its evidence, and let the player choose an action.

Open design decisions include how a player claims and publishes a character, which fields each link exposes, how a player withdraws a profile or snapshot, and how optional local sync works. Record these in a proposed ADR against the current local-only architecture before implementing hosted transfers. The release sequence and preservation requirements above are settled.
