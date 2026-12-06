"""advice: the advice packet of `wowlab char advise` (M25-20, ADR-0032 stage one).

The packet is one self-contained text file under the user data directory
(`<user data>/advice/<flavor>/<account>/<realm>/<character>.txt`) that a
player gives, by hand, to whichever assistant they use: the character's
gear, keys and macros in a compact form, what `macros check` and `binds
coach` found, the key-cost table in use, and the grammar of a proposal
(`proposal`, docs/LAB_PLAN.md §16.5 F3, as amended 2026-12-01) with three
worked examples. The player brings a proposal back; the validator checks
it before anything is planned. This module makes no network request, holds
no key and knows no provider (ADR-0032 stage one).

What a packet leaves out (ADR-0032 as amended 2026-11-23, `redactor`): the
Battle.net account folder's name, email addresses, BattleTags, GUIDs, the
home folder, the login name inside a path, and anything shaped like a key
or token (`KEY`). Character, realm and guild names, the player's own and
other players' in macro lines, stay as they are. The packet is built
without a path or a GUID; the redactor runs on each field before `shown`
escapes it, and once more over the whole text.

What it writes: only the packet file, under `default_folder()` (or the
folder a test gives), whose folder `save` refuses, before and after making
it, when it or a folder above it holds `.build.info` or `.flavor.info`
(L1). The file is written to a new temp name beside it and moved over the
old packet whole.

The grammar the packet teaches is `proposal`'s, read from that module (its
`OPS` and `RULES`); a reason code the packet does not explain fails a test.
"""

from __future__ import annotations

import os
import re
import unicodedata
import uuid
from collections.abc import Callable, Iterable, Mapping, Sequence
from pathlib import Path

import platformdirs

from wowlab_core import doctorredact, labaddon, macrocheck, proposal, redact
from wowlab_core.lookstore import LookLocationError, refuse_install
from wowlab_core.snapshot import make_private_dirs

__all__ = [
    "FORMAT",
    "KEY",
    "OP_WORDS",
    "RULE_WORDS",
    "AdviceError",
    "character_for",
    "default_folder",
    "examples",
    "grammar",
    "packet_path",
    "redactor",
    "save",
    "shown",
]

FORMAT = 1
"""The packet's format number, said on its first line."""


class AdviceError(Exception):
    """The packet could not be written, in a player's words."""


# ─── what the packet teaches ─────────────────────────────────────────────────

OP_WORDS: Mapping[str, str] = {
    "bind": "key, command: put a binding command on a key (the key's old command goes)",
    "unbind": "key: clear the key",
    "macro set": "scope, id, body: replace the body of one existing macro",
    "macro add": 'scope ("account" or "character"), name, body: a new macro',
    "macro remove": "scope, id: delete one existing macro",
    "patch": (
        "addon, file, version, sha256, diff: change one text file of one installed "
        "addon (never the wowlab addon)"
    ),
}
"""One line per op of `proposal.OPS`: its fields and what it does."""

RULE_WORDS: Mapping[str, str] = {
    "toml": "the proposal is not readable as TOML (the line is given)",
    "format": (
        "readable, but not this shape: an unknown key, a missing field, a value that is "
        "not text, or a diff that is not one plain unified diff of one file"
    ),
    "size": f"over {proposal.MAX_BYTES} bytes or over {proposal.MAX_CHANGES} changes",
    "character": "the proposal names another character than the one it is checked against",
    "conflict": "one key, one macro or one file is changed twice in one proposal",
    "key": "not a key name the game writes (see Keys and modifiers above)",
    "command": "a binding command this character's record does not list",
    "macro-name": f"a new macro's name: 1 to {proposal.NAME_LIMIT} characters, no control character, no double quote",
    "macro-body": "a control character in a body, or a line the macro file would read as END or VER",
    "macro-length": f"a body over {macrocheck.LENGTH_LIMIT} characters",
    "macro-missing": "no macro of this scope has this id",
    "macro-address": "two macros of this scope share this id, so it names neither",
    "unbalanced-brackets": "a command line whose [ and ] do not pair up",
    "spell": "a spell name this character's spellbook does not carry",
    "code": "a line that runs code or a console command (see Code lines above)",
    "escape": "a | in a new or changed line",
    "patch-path": (
        "the addon is not one plain folder name, or the file not one plain path to a text "
        "file in it, or the diff's --- and +++ lines name another file"
    ),
    "patch-addon": "the wowlab addon, or no installed addon of that name",
    "patch-version": "the version is not one the addon's TOC files give",
    "patch-hash": "sha256 is not the file's current digest (the file changed since)",
    "patch-apply": "a hunk's old lines are not the file's lines exactly where it says",
    "patch-text": "a character in the diff that a screen does not show as itself",
}
"""One line per reason code of `proposal.RULES`."""


def grammar(name: str) -> str:
    """The proposal grammar and its rules, for the character folder `name`."""
    ops = "\n".join(f'  op = "{op}"  {OP_WORDS[op]}' for op in proposal.OPS)
    rules = "\n".join(f"  {rule}: {RULE_WORDS[rule]}" for rule in proposal.RULES)
    return f"""\
## How to answer: a proposal

Answer with one proposal: a small TOML document, and nothing else in it.
wowlab checks every change against this character's own data before
anything is planned, refuses the whole proposal with every reason when one
change fails, and shows the player the plan before anything is written. A
proposal is data: nothing in it is run.

The shape:

  character = "{name}"

  [[change]]
  op = "..."
  (the fields of that op, below)

Each change is one [[change]] table with op and exactly the fields of that
op, each a TOML string; no other key is allowed, anywhere.

{ops}

Macros are addressed by scope and id, never by name. scope is "account" or
"character"; id is the macro's id exactly as its VER line writes it, which
is the id shown in brackets in the Macros section above. The game allows
blank and repeated macro names, so a name says nothing about which macro
it is, and a macro add may repeat a name.

A body is the macro's text with its lines joined by a line feed. Write it
as a TOML literal string ('''...''') so that a backslash stays a
backslash; a line feed right after the opening ''' is not part of it.

Keys and modifiers: modifiers first, each at most once and in this order:
ALT-, CTRL-, SHIFT-, META- (each also as LALT-, RALT- and so on); then one
key: a single printable character or an upper-case name such as F12,
BUTTON3, NUMPAD1 or MOUSEWHEELUP. Write a key the way the Keys section
writes it.

Binding commands: a bind's command must be one this character's record
lists, written exactly as listed in the Keys section.

Spells: a new or changed /cast, /castsequence, /castrandom, #show or
#showtooltip line may name only a spell in this character's spellbook
(compared without case). A line kept byte for byte from the same macro is
the player's own and is not checked again.

Code lines: a new or changed line may not run code or a console command:
/run, /script, /console, /dump, /tinspect, in any spelling or language the
game has, and /click. Such a line is refused unless it is already, byte
for byte, a line of the same macro; it cannot be copied into another macro.

No | anywhere in a new or changed line: the game reads it as the start of
an escape sequence.

Patches: diff is one plain unified diff of that one file: a --- line and a
+++ line naming it (an a/ or b/ prefix is allowed), then its @@ hunks, and
nothing else. Git's extended headers (diff --git, index, rename, copy,
mode, new file, deleted file, similarity) and binary patches are refused,
and so are a second file, a creation and a deletion. Each hunk must match
the file's current lines exactly where it says (no offset, no fuzz), and
sha256 is the lower-case hex SHA-256 of the file before the change.

What the checker answers, by reason code:

{rules}
"""


def examples(name: str) -> str:
    """Three worked proposals for the character folder `name`. The keys,
    commands, ids and spells are examples: an answer uses the ones this
    packet lists."""
    return f"""\
## Three worked examples

The keys, commands, macro ids, spells and addon below show the shape only;
an answer uses the ones this packet lists.

Example 1: move a button to an easier key and clear the old one.

  character = "{name}"

  [[change]]
  op = "bind"
  key = "SHIFT-2"
  command = "ACTIONBUTTON8"

  [[change]]
  op = "unbind"
  key = "CTRL-F"

Example 2: change one macro, found by scope and id, and add a new one.

  character = "{name}"

  [[change]]
  op = "macro set"
  scope = "character"
  id = "0100000000000002"
  body = '''
  #showtooltip Corruption
  /cast [@mouseover,harm,nodead][harm,nodead] Corruption'''

  [[change]]
  op = "macro add"
  scope = "character"
  name = "Pet attack"
  body = '''/petattack'''

Example 3: remove a macro, and patch one line of an addon's file.

  character = "{name}"

  # This id is a made-up shape, not one of this character's macros: a real
  # answer names an id from the macros above.
  [[change]]
  op = "macro remove"
  scope = "account"
  id = "0000000000000001"

  [[change]]
  op = "patch"
  addon = "SomeAddon"
  file = "Core.lua"
  version = "1.2.3"
  sha256 = "<the 64 hex digits of Core.lua before the change>"
  diff = '''
  --- a/Core.lua
  +++ b/Core.lua
  @@ -10,1 +10,1 @@
  -local delay = 5
  +local delay = 2
  '''

In a real proposal each line starts at the left margin: the two spaces
here only set the examples apart.
"""


# ─── what the packet says, made safe to paste ────────────────────────────────

_HIDDEN = frozenset({"Cc", "Cf", "Cs", "Zl", "Zp", "Co", "Cn"})


def shown(text: str) -> str:
    """`text` with every character a screen does not show as itself (a
    control, format or separator character, a lone surrogate, or none
    assigned) written as
    `<U+XXXX>`, so a macro body cannot break a line of the packet or
    reorder it."""
    return "".join(f"<U+{ord(c):04X}>" if unicodedata.category(c) in _HIDDEN else c for c in text)


KEY = "<KEY>"
"""What a key or token in the packet is replaced with."""

# Conservative shapes of a key or token (ADR-0032 as amended 2026-11-23,
# "every key or token"): the prefixes of the common providers' keys, a
# bearer token, a JSON web token, and the value after a word like `key=` or
# `token:`. A false positive costs a placeholder in the player's own packet.
_TOKEN_RES = (
    re.compile(r"\b(?:gh[pousr]_|github_pat_)[A-Za-z0-9_]{16,}"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{16,}"),
    re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}"),
    re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    re.compile(r"\bAIza[0-9A-Za-z_-]{30,}"),
    # Each part bounded, so a long run of `eyJa-eyJa-…` with no dot costs a
    # bounded look from each start instead of a scan to its end.
    re.compile(r"\beyJ[A-Za-z0-9_-]{8,4096}+\.[A-Za-z0-9_-]{8,4096}+\.[A-Za-z0-9_-]*+"),
    re.compile(r"(?i)(?<=\bbearer )[A-Za-z0-9._~+/-]{12,}=*"),
)
# The value after such a word is replaced only when it looks like a secret:
# 16 or more hex digits, or 20 or more characters mixing lower case, upper
# case and digits. A key binding such as CTRL-SHIFT-NUMPAD1 (all upper
# case) is neither, so the grammar and the keys stay as they are.
#
# The word is taken whole from the start of its run, possessively, and
# tested for the keyword afterwards: a pattern that searched for the keyword
# inside the run backtracked in cubic time on a long run of letters and
# hyphens (`key-key-key-…`).
_KEYWORD_RE = re.compile(
    r"(?i:(?<![a-z_-])([a-z_-]++)(\s*+[:=]\s*+[\"']?))" r"([A-Za-z0-9_+/.=-]++)"
)
# The value is taken whole and possessively too, and judged in `_keyword`:
# `=` is both a separator and a value character, so lookaheads on the value
# rescanned `key=key=key=…` in quadratic time.
_HEX_VALUE_RE = re.compile(r"[0-9A-Fa-f]{16,}")

_SECRET_WORD_RE = re.compile(r"key|token|secret|passw(?:or)?d", re.IGNORECASE)


def _tokens(text: str) -> str:
    """`text` with every key or token shape in it replaced by `KEY`."""
    for pattern in _TOKEN_RES:
        text = pattern.sub(KEY, text)
    return _KEYWORD_RE.sub(_keyword, text)


def _keyword(m: re.Match[str]) -> str:
    """One `word = value` match: the value replaced by `KEY` when the word
    names a key, token, secret or password and the value looks like one."""
    word, between, value = m[1], m[2], m[3]
    if not _SECRET_WORD_RE.search(word):
        return m[0]
    secret = _HEX_VALUE_RE.fullmatch(value) is not None or (
        len(value) >= 20
        and any(c.islower() for c in value)
        and any(c.isupper() for c in value)
        and any(c.isdigit() for c in value)
    )
    return word + between + KEY if secret else m[0]


def redactor(root: Path | None, accounts: Iterable[str] = ()) -> Callable[[str], str]:
    """ADR-0032 as amended 2026-11-23: the account folders (of the install
    at `root`, wowlab's store, and `accounts`), email addresses,
    BattleTags, GUIDs, the home folder, the login name in a path and every
    key or token shape (`KEY`) are replaced; character, realm and guild
    names are not. Run it on a field's own text before `shown` escapes it,
    so an invisible character cannot split an address from the pattern."""
    found = doctorredact.identities(root)
    users, _ = doctorredact.machine_names()
    names = redact.Redactor(
        accounts=[*found.accounts, *accounts],
        users=users,
        homes=doctorredact.home_folders(),
    )
    return lambda text: _tokens(names(text))


# ─── what the validator checks a proposal against ────────────────────────────


def character_for(
    name: str, record: labaddon.CharDB | None, macros: Sequence[macrocheck.SourceMacro]
) -> proposal.Character:
    """The character a proposal is checked against: its folder name, the
    binding commands and learned spell names its lab-addon record lists
    (none without a schema-3 record), and its macros as read. No frame is
    listed: the record does not name the frames a /click may press, so a
    new /click line is refused."""
    commands: set[str] = set()
    spells: set[str] = set()
    if isinstance(record, labaddon.CharDBV3):
        if isinstance(record.bindings, labaddon.Bindings):
            commands = {b.command for b in record.bindings.list_}
        if isinstance(record.spellbook, labaddon.Spellbook):
            book = record.spellbook
            future = (book.item_types or {}).get("FutureSpell")
            spells = {
                i.spell_name
                for i in book.list_
                if i.spell_name is not None and (future is None or i.type != future)
            }
    return proposal.Character(
        name=name,
        binding_commands=frozenset(commands),
        spells=frozenset(spells),
        macros=tuple(macros),
    )


# ─── the file ────────────────────────────────────────────────────────────────


def default_folder() -> Path:
    """`<user data>/advice`, where `save` writes packets."""
    return platformdirs.user_data_path("wowlab") / "advice"


def _component(part: str) -> str:
    if not part or part in {".", ".."} or any(c in part for c in "/\\\x00") or part != part.strip():
        raise AdviceError(f"{part!r} cannot name a folder of wowlab's data folder")
    return part


def packet_path(parts: Sequence[str], folder: Path | None = None) -> Path:
    """`folder/<flavor>/<account>/<realm>/<character>.txt`: each part one
    folder name as the install spells it."""
    *folders, last = [_component(p) for p in parts]
    return (default_folder() if folder is None else folder).joinpath(*folders, f"{last}.txt")


def save(text: str, parts: Sequence[str], *, folder: Path | None = None) -> Path:
    """Write `text` as the packet of `parts` (`packet_path`), over an older
    one, whole. Raises `AdviceError`."""
    target = packet_path(parts, folder)
    where = target.parent
    try:
        refuse_install(where, "advice packets")
        make_private_dirs(where)
        refuse_install(where, "advice packets")
    except LookLocationError as exc:
        raise AdviceError(str(exc)) from None
    except OSError as exc:
        raise AdviceError(f"{where}: {exc.strerror or exc}") from None
    temporary = where / f".{target.name}.{uuid.uuid4().hex}.tmp"
    try:
        with temporary.open("xb") as handle:
            handle.write(text.encode("utf-8"))
            handle.flush()
            os.fsync(handle.fileno())
        temporary.replace(target)
    except OSError as exc:
        temporary.unlink(missing_ok=True)
        raise AdviceError(f"{target}: {exc.strerror or exc}") from None
    return target
