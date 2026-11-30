# Probe from review of m22/19-share-strings; reproduces a GSE noExport sequence shown in full when it comes in GSE's own COLLECTION export envelope
"""Review probe for `sharestring`'s GSE protected-content check (M22-19).

CONSTRUCTED INPUT (L8, boundary case), built with `_share_build.py`.

`docs/LAB_FORMATS.md` §18 and the module docstring promise that a plain
`!GSE3!` sequence whose `MetaData.noExport` is set is "shown as protected
too, with no value of it". But GSE's export dialog (`GSE_GUI/Export.lua`,
`compileExport`, at the `d6d699a4` the branch cites) never writes a bare
sequence: every `!GSE3!` export is
`EncodeMessage({type = "COLLECTION", payload = {Sequences = {[name] = seq},
Variables = …, Macros = …, ElementCount = n}})`. `_gse_protected` looks only
at the top object and at its second item, so for the shape GSE writes the
check never fires, and a protected sequence's macro text is listed.

Positive control: the bare-sequence shape the branch's own test uses is
still refused as protected, so the envelope is the only difference.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from _share_build import cbor_string

from wowlab_core import sharestring

SECRET = "/cast SecretOpener"


def _paid() -> dict[str, object]:
    return {"MetaData": {"Name": "Paid", "noExport": True}, "Macros": [{"Actions": [SECRET]}]}


def test_positive_control_bare_sequence_is_protected_constructed() -> None:
    report = sharestring.read(cbor_string("!GSE3!", _paid()))
    assert (report.state, report.protected_why) == ("protected", "marked")


def test_noexport_sequence_inside_a_collection_is_not_shown_constructed() -> None:
    collection = {
        "type": "COLLECTION",
        "payload": {"Sequences": {"Paid": _paid()}, "ElementCount": 1},
    }
    report = sharestring.read(cbor_string("!GSE3!", collection))
    assert SECRET not in [row.value for row in report.rows]
    assert report.state == "protected"
