"""A desired-state file with a key of 40,000 parts (M25-37, security review).

`tomllib` slows sharply on a long dotted key: `a.a.….b = 1` with 40,000
parts took 15 s, inside the old 4 MiB cap, and the Characters home runs
`state plan` on every page load. `desiredstate.from_toml` refuses a line
with more than `MAX_KEY_DOTS` dots outside strings before `tomllib` reads
it. Every input here is `constructed` (L8: a hostile boundary). The CPU
time is read with `time.process_time`, so this file runs in the serial
pass (`SERIAL_FILES` in conftest.py).
"""

from __future__ import annotations

import time

import pytest

from wowlab_core import desiredstate

_HEAD = (
    'format = "wowlab-desired-state"\nversion = 1\nflavor = "f"\naccount = "a"\ncharacter = "r/c"\n'
)


def test_a_key_of_40000_parts_is_refused_fast_constructed() -> None:
    text = _HEAD + ".".join(["a"] * 40_000) + ".b = 1\n"
    assert len(text.encode("utf-8")) < desiredstate.MAX_STATE_BYTES
    start = time.process_time()
    with pytest.raises(desiredstate.StateFileError, match="has a key with too many parts"):
        desiredstate.from_toml(text)
    assert time.process_time() - start < 1.0


def test_a_whole_file_of_dots_is_scanned_fast_constructed() -> None:
    """The scan is linear: a file at the cap, one dot short on every line,
    is read through in well under a second."""
    line = ".".join(["a"] * (desiredstate.MAX_KEY_DOTS + 1)) + " = 1\n"
    text = _HEAD + line * ((desiredstate.MAX_STATE_BYTES - len(_HEAD)) // len(line) - 1)
    start = time.process_time()
    with pytest.raises(desiredstate.StateFileError):
        desiredstate.from_toml(text)
    assert time.process_time() - start < 1.0


def test_dots_inside_strings_and_comments_do_not_count_constructed() -> None:
    dots = "." * 100
    text = (
        _HEAD
        + f"# {dots}\n"
        + "[cvars]\n"
        + f'"{dots}" = "{dots}"\n'
        + f'"a\\"{dots}" = \'{dots}\'\n'
    )
    state = desiredstate.from_toml(text)
    assert state.cvars == {dots: dots, f'a"{dots}': dots}
    many = _HEAD + "[cvars]\n" + ".".join(['"x"'] * 18) + ' = "1"\n'
    with pytest.raises(desiredstate.StateFileError, match="line 7"):
        desiredstate.from_toml(many)


@pytest.mark.parametrize("opened", ['"""a""""', "'''a''''"], ids=["basic", "literal"])
def test_a_multi_line_string_with_a_stray_quote_cannot_hide_a_long_key_constructed(
    opened: str,
) -> None:
    """Security review: a multi-line string closed with one quote too many
    left a stray quote that the scanner took for a string to the line's end,
    hiding a 20,000-part key from the count (about 4 minutes in tomllib at
    1 MiB). Any multi-line string is now refused, and fast."""
    key = ".".join(["a"] * 20_000)
    text = _HEAD + "y = {p = " + opened + ", " + key + " = 1}\n"
    assert len(text.encode("utf-8")) < desiredstate.MAX_STATE_BYTES
    start = time.process_time()
    with pytest.raises(
        desiredstate.StateFileError,
        match=r"uses a multi-line string, which wowlab's files never hold \(line 6\)",
    ):
        desiredstate.from_toml(text)
    assert time.process_time() - start < 1.0


def test_the_cap_is_one_mebibyte_constructed() -> None:
    assert desiredstate.MAX_STATE_BYTES == 1024 * 1024
    with pytest.raises(desiredstate.StateFileError, match="byte limit"):
        desiredstate.from_toml("#" * (desiredstate.MAX_STATE_BYTES + 1))
