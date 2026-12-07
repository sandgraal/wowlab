"""luatokens: a Lua 5.1 tokenizer over bytes, for reading addon code as text
(M25-22).

It splits a file into names, keywords, strings, numbers and operators, and
drops whitespace and comments. Nothing is evaluated, called or loaded (L3):
the tokens are data for a static scan (`addonhealth`) and for finding the
one table literal in each of the client's API documentation files
(`apidocs`). It never raises on bad input, and its time is linear in the
input's size whatever the input: a quote with no closing quote on its line
is one `other` token for everything it spans and the scan goes on after it
(each byte is matched once); a long string
or long comment with no closing bracket runs to the end of the file, as Lua
would read it before refusing.

Lua 5.1's lexical rules (the client's Lua is taken to be 5.1, **[verify]**
for Forever, as `luadata` says): names are ASCII letters, digits and `_`
not starting with a digit; short strings end at their quote, a backslash
escaping the next byte (a line break included); long brackets
`[[ ]]`, `[==[ ]==]` and comments `--[[ ]]` match only a closing bracket
with as many `=`; a `--` not followed by a long bracket comments to the end
of the line. A few later operators (`//`, `::`, `<<`, `>>`, `&`, `~`, `|`)
are taken as single tokens so code written for a later Lua does not split
oddly; none of them changes what a 5.1 file holds.
"""

from __future__ import annotations

import bisect
import re
from typing import Literal, NamedTuple

__all__ = [
    "KEYWORDS",
    "Lines",
    "Token",
    "TokenKind",
    "string_body",
    "tokenize",
]

KEYWORDS = frozenset(
    {
        b"and",
        b"break",
        b"do",
        b"else",
        b"elseif",
        b"end",
        b"false",
        b"for",
        b"function",
        b"goto",
        b"if",
        b"in",
        b"local",
        b"nil",
        b"not",
        b"or",
        b"repeat",
        b"return",
        b"then",
        b"true",
        b"until",
        b"while",
    }
)

TokenKind = Literal["name", "keyword", "string", "number", "op", "other"]


class Token(NamedTuple):
    kind: TokenKind
    text: bytes  # the token's bytes as written; a string's include its quotes or brackets
    start: int  # offset of its first byte in the file


_TOKEN = re.compile(
    rb"""
    [ \t\f\v\r\n]*  # whitespace before a token is taken with it: one match per token
    (?:(?P<long>(?:--)?\[(?P<eq>=*)\[)
    |(?P<comment>--[^\r\n]*)
    |(?P<string>"(?:[^"\\\r\n]|\\(?:\r\n|\n\r|[\s\S]))*(?P<dq>")?
               |'(?:[^'\\\r\n]|\\(?:\r\n|\n\r|[\s\S]))*(?P<sq>')?)
    |(?P<number>0[xX][0-9A-Fa-f]*(?:\.[0-9A-Fa-f]*)?(?:[pP][+-]?[0-9]+)?
               |(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?)
    |(?P<name>[A-Za-z_][A-Za-z0-9_]*)
    |(?P<op>\.\.\.|\.\.|==|~=|<=|>=|::|<<|>>|//|[-+*/%^\#&~|<>=(){}\[\];:,.])
    |(?P<other>[\s\S])
    |(?P<end>$))
    """,
    re.VERBOSE,
)


def tokenize(data: bytes) -> list[Token]:
    """The tokens of `data`, whitespace and comments dropped. Never raises."""
    out: list[Token] = []
    append = out.append
    match = _TOKEN.match
    keywords = KEYWORDS
    pos = 0
    n = len(data)
    while pos < n:
        m = match(data, pos)
        if m is None:  # pragma: no cover - `other` matches any byte
            break
        kind = m.lastgroup
        end = m.end()
        if kind == "end":
            break
        pos = m.start(kind)  # type: ignore[arg-type]
        if kind == "name":
            text = m.group(kind)
            append(Token("keyword" if text in keywords else "name", text, pos))
        elif kind == "string":
            # A quote with no closing quote before the line ends is one
            # `other` token for all it spans, and the scan goes on after it:
            # never tried again from the next byte (linear on any input).
            closed = m.group("dq") is not None or m.group("sq") is not None
            append(Token("string" if closed else "other", m.group(kind), pos))
        elif kind == "op" or kind == "number" or kind == "other":
            append(Token(kind, m.group(kind), pos))  # type: ignore[arg-type]
        elif kind == "long":
            closing = b"]" + m.group("eq") + b"]"
            found = data.find(closing, end)
            end = n if found < 0 else found + len(closing)
            if not m.group("long").startswith(b"--"):
                append(Token("string", data[pos:end], pos))
        # comments are dropped
        pos = end
    return out


def string_body(token: Token) -> bytes:
    """A string token's contents between its quotes or long brackets, escapes
    left as written. A long string's first line break is part of its
    brackets in Lua and is left out here too."""
    text = token.text
    if text[:1] in (b'"', b"'"):
        return text[1:-1]
    open_end = text.index(b"[", 1) + 1
    level = open_end - 2
    body = text[open_end:]
    closing = b"]" + b"=" * level + b"]"
    if body.endswith(closing):
        body = body[: -len(closing)]
    if body.startswith(b"\r\n") or body.startswith(b"\n\r"):
        return body[2:]
    if body[:1] in (b"\r", b"\n"):
        return body[1:]
    return body


class Lines:
    """Offset to line number for one file. A line ends at LF; a file with no
    LF and some CR (classic Mac line endings) ends its lines at CR."""

    def __init__(self, data: bytes) -> None:
        sep = b"\n" if b"\n" in data or b"\r" not in data else b"\r"
        self._ends = [m.start() for m in re.finditer(re.escape(sep), data)]

    def line(self, offset: int) -> int:
        """The 1-based line holding byte `offset`."""
        return bisect.bisect_left(self._ends, offset) + 1
