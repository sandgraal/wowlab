"""`apidocs`: the client's API documentation read through `casc` (M25-22),
and `luatokens`, the tokenizer it and the addon scan share.

The documentation files are Blizzard's and never enter the repository
(ADR-0033): `parse_doc` is graded on constructed files in their shape
(labelled `constructed`), the reader's lookups on a stand-in source, and
what the real files held on the derived fixture
(`test_casc_names.py`, beside this file) and the owner's `@live` check
(`lab/core/tests/test_apidocs_live.py`).
"""

from __future__ import annotations

import pytest

from wowlab_core import apidocs, casc, luatokens

pytestmark = pytest.mark.parser

DOC = b"""local Lab =
{
\tName = "Lab",
\tType = "System",
\tNamespace = "C_Lab",
\tEnvironment = "All",

\tFunctions =
\t{
\t\t{
\t\t\tName = "GetThing",
\t\t\tType = "Function",

\t\t\tArguments =
\t\t\t{
\t\t\t\t{ Name = "id", Type = "number", Nilable = false, Default = Enum.LabKind.First },
\t\t\t},
\t\t},
\t\t{
\t\t\tName = "SetThing",
\t\t\tType = "Function",
\t\t},
\t},

\tEvents =
\t{
\t\t{
\t\t\tName = "LabEvent",
\t\t\tType = "Event",
\t\t},
\t},

\tTables =
\t{
\t},
};

APIDocumentation:AddDocumentationTable(Lab);
"""


def test_a_system_gives_its_namespace_and_functions_constructed() -> None:
    assert apidocs.parse_doc(DOC) == ("C_Lab", frozenset({"GetThing", "SetThing"}))


def test_a_system_without_a_namespace_gives_none_constructed() -> None:
    data = DOC.replace(b'\tNamespace = "C_Lab",\n', b"")
    assert apidocs.parse_doc(data) is None


def test_a_file_with_no_table_is_refused_constructed() -> None:
    with pytest.raises(ValueError, match="no table"):
        apidocs.parse_doc(b"-- nothing here\nprint('x')\n")


def test_the_call_after_the_table_is_never_read_constructed() -> None:
    data = DOC + b'local Other = { Namespace = "C_Other", Functions = { { Name = "X" } } }\n'
    assert apidocs.parse_doc(data) == ("C_Lab", frozenset({"GetThing", "SetThing"}))


class _Root:
    def __init__(self, names: dict[str, int]) -> None:
        self.names = names

    def find_named(self, path: str) -> list[int]:
        return [self.names[path]] if path in self.names else []


class _Index:
    version = "1.2.3.45678"


class _Report:
    index = _Index()


class _Source:
    """A stand-in for `casc.CascSource`: paths to ids, ids to bytes."""

    def __init__(self, files: dict[str, bytes], fail: frozenset[str] = frozenset()) -> None:
        self.ids = {path: i for i, path in enumerate(files, start=100)}
        self.data = {self.ids[p]: d for p, d in files.items()}
        self.fail = {self.ids[p] for p in fail}
        self.root = _Root(self.ids)
        self.report = _Report()

    def read(self, fdid: int, *, limit: int) -> memoryview:
        if fdid in self.fail:
            raise casc.FileUnavailable("not local", fdid, "not_local")
        data = self.data[fdid]
        assert len(data) <= limit
        return memoryview(data)


TOC = f"{apidocs.DOCS_FOLDER}/Blizzard_APIDocumentationGenerated.toc"


def _doc(namespace: str, *names: str) -> bytes:
    fns = ", ".join(f'{{ Name = "{n}", Type = "Function" }}' for n in names)
    return f'local X = {{ Namespace = "{namespace}", Functions = {{ {fns} }} }};\n'.encode()


def test_the_reader_follows_the_toc_and_merges_namespaces_constructed() -> None:
    toc = b"## Title: Docs\r\n\r\nOneDocumentation.lua\r\nTwoDocumentation.lua\r\nGone.lua\r\n"
    source = _Source(
        {
            TOC: toc,
            f"{apidocs.DOCS_FOLDER}/OneDocumentation.lua": _doc("C_Lab", "A", "B"),
            f"{apidocs.DOCS_FOLDER}/TwoDocumentation.lua": _doc("C_Lab", "C"),
        }
    )
    docs = apidocs.read_api_docs(source)  # type: ignore[arg-type]
    assert docs.version == "1.2.3.45678"
    assert dict(docs.namespaces) == {"C_Lab": frozenset({"A", "B", "C"})}
    assert docs.files == 3 and docs.unread == ("Gone.lua",) and docs.functions == 3


def test_a_file_not_on_this_computer_is_counted_unread_constructed() -> None:
    one = f"{apidocs.DOCS_FOLDER}/One.lua"
    two = f"{apidocs.DOCS_FOLDER}/Two.lua"
    source = _Source(
        {TOC: b"One.lua\nTwo.lua\n", one: _doc("C_A", "X"), two: _doc("C_B", "Y")},
        fail=frozenset({two}),
    )
    docs = apidocs.read_api_docs(source)  # type: ignore[arg-type]
    assert list(docs.namespaces) == ["C_A"] and docs.unread == ("Two.lua",)


@pytest.mark.parametrize(
    ("files", "why"),
    [
        ({}, "do not name"),
        ({TOC: b"## Title: Docs\n"}, "lists no documentation file"),
        ({TOC: b"Gone.lua\n"}, "none of the 1 documentation files"),
    ],
    ids=["no-toc", "empty-toc", "nothing-read"],
)
def test_no_documentation_is_said_not_guessed_constructed(
    files: dict[str, bytes], why: str
) -> None:
    with pytest.raises(apidocs.ApiDocsUnavailable, match=why):
        apidocs.read_api_docs(_Source(files))  # type: ignore[arg-type]


# ─── luatokens ───────────────────────────────────────────────────────────────


def _kinds(data: bytes) -> list[tuple[str, bytes]]:
    return [(t.kind, t.text) for t in luatokens.tokenize(data)]


def test_tokens_drop_space_and_comments_and_keep_their_offsets_constructed() -> None:
    data = b"local x = 1 -- note\n--[[ long\ncomment ]] x = x .. 'a'"
    toks = luatokens.tokenize(data)
    assert [(t.kind, t.text) for t in toks] == [
        ("keyword", b"local"),
        ("name", b"x"),
        ("op", b"="),
        ("number", b"1"),
        ("name", b"x"),
        ("op", b"="),
        ("name", b"x"),
        ("op", b".."),
        ("string", b"'a'"),
    ]
    assert all(data[t.start : t.start + len(t.text)] == t.text for t in toks)


def test_long_strings_match_their_level_constructed() -> None:
    data = b"a = [==[ x ]] ]=] ]==] b = [[\nfirst]]"
    toks = luatokens.tokenize(data)
    strings = [t for t in toks if t.kind == "string"]
    assert [luatokens.string_body(t) for t in strings] == [b" x ]] ]=] ", b"first"]
    assert [t.text for t in toks if t.kind == "name"] == [b"a", b"b"]


def test_escapes_and_an_unclosed_quote_are_read_without_error_constructed() -> None:
    assert _kinds(b'"a\\"b" x') == [("string", b'"a\\"b"'), ("name", b"x")]
    assert _kinds(b"'it\\\nnext' y") == [("string", b"'it\\\nnext'"), ("name", b"y")]
    # An unclosed quote is one token for all it spans, then the scan goes on.
    assert _kinds(b'"open\nz') == [("other", b'"open'), ("name", b"z")]
    assert _kinds(b"'a\\'\nz") == [("other", b"'a\\'"), ("name", b"z")]


def test_numbers_and_operators_constructed() -> None:
    assert _kinds(b"0x1F 3.5e-2 .5 a~=b ...") == [
        ("number", b"0x1F"),
        ("number", b"3.5e-2"),
        ("number", b".5"),
        ("name", b"a"),
        ("op", b"~="),
        ("name", b"b"),
        ("op", b"..."),
    ]


def test_lines_count_lf_and_cr_only_files_constructed() -> None:
    lf = luatokens.Lines(b"a\nb\r\nc")
    assert [lf.line(i) for i in (0, 1, 2, 5)] == [1, 1, 2, 3]
    cr = luatokens.Lines(b"a\rb\rc")
    assert [cr.line(i) for i in (0, 2, 4)] == [1, 2, 3]
