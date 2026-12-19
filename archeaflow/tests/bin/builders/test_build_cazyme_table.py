"""Tests for build_cazyme_table.py's split_cazy_token()."""

import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "bin" / "builders"))
import build_cazyme_table as bct  # noqa: E402


@pytest.mark.parametrize("token,cls,fam,subfam", [
    ("GH13", "GH", "13", None),
    ("GH13_49", "GH", "13", "49"),
    ("CBM50", "CBM", "50", None),
    ("GT2", "GT", "2", None),
    ("PL1_7", "PL", "1", "7"),
    ("AA10", "AA", "10", None),
])
def test_split_cazy_token_known_shapes(token, cls, fam, subfam):
    # split_cazy_token was replaced at schema 0.6.0 by two functions:
    # split_family gives (base_family, subfamily), split_base gives
    # (class, number). The contract each asserts is unchanged.
    base, got_subfam = bct.split_family(token)
    got_cls, got_fam = bct.split_base(base)
    assert got_cls == cls
    assert got_fam == fam
    if subfam is None:
        assert got_subfam == ""
    else:
        assert got_subfam == subfam


@pytest.mark.parametrize("token", [
    "GH1|GH3",       # multi-hit joined string (shouldn't reach here in practice —
                      # the parser already splits these into separate rows — but
                      # the split function itself must not mis-split it if it does)
    "GH13(1-300)",    # uncleaned/coordinate-bearing text
    "",
    None,
])
def test_split_cazy_token_never_guesses_on_unrecognized_shape(token):
    # The contract that matters: an unrecognised shape yields nothing, never a
    # plausible-looking guess. split_family signals that with None, split_base
    # with an empty string.
    base, subfam = bct.split_family(token)
    assert base is None and subfam is None
    cls, fam = bct.split_base(base or "")
    assert cls == "" and fam == ""
