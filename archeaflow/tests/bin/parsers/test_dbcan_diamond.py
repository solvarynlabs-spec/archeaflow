"""Empty-output contract for the dbCAN DIAMOND parser.

dbCAN degrades gracefully when its DIAMOND CAZy search fails or returns no
alignments: it writes an EMPTY diamond.out and falls back to HMMER-only
evidence. The parser must therefore treat a 0-byte (or whitespace-only)
diamond.out as "no DIAMOND hits" -- a legitimate empty result carrying the
canonical schema -- rather than raising.

Observed in the C.4 combined real run: sample_2's DIAMOND step was OOM-killed
and dbCAN wrote a 0-byte diamond.out; the parser's refusal to read an empty
file crashed the whole canonical cazyme build. Absence of hits (empty file)
and absence of the tool (missing file) are distinct outcomes (AF-6): empty is
zero, missing is "tool did not run".
"""

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "bin" / "parsers"))

import dbcan_diamond

CANONICAL_COLUMNS = dbcan_diamond.CANONICAL_COLUMNS


@pytest.fixture
def blank_diamond(tmp_path):
    """A 0-byte diamond.out, exactly what dbCAN writes on a failed/no-hit run."""
    path = tmp_path / "diamond.out"
    path.write_text("")
    return path


@pytest.fixture
def whitespace_diamond(tmp_path):
    """A whitespace-only diamond.out; read_table would also reject this."""
    path = tmp_path / "diamond.out"
    path.write_text("  \n\t\n")
    return path


def test_empty_diamond_is_a_valid_zero_hit_result(blank_diamond):
    result = dbcan_diamond.parse(str(blank_diamond), sample_id="sample_2")

    assert result.data.empty
    # The empty result still carries the full canonical schema so downstream
    # builders do not have to special-case zero-hit genomes.
    assert list(result.data.columns) == CANONICAL_COLUMNS
    assert result.sample_id == "sample_2"
    assert result.parser == "dbcan_diamond"
    assert any("No DIAMOND CAZyme hits detected." in w for w in result.warnings)


def test_whitespace_only_diamond_is_treated_as_empty(whitespace_diamond):
    result = dbcan_diamond.parse(str(whitespace_diamond), sample_id="sample_2")

    assert result.data.empty
    assert list(result.data.columns) == CANONICAL_COLUMNS


def test_missing_file_still_raises(tmp_path):
    # AF-6: absence of the file means the tool did not run, which is NOT the
    # same as the tool running and finding nothing. Missing must keep raising.
    with pytest.raises(FileNotFoundError):
        dbcan_diamond.parse(str(tmp_path / "no_such.out"), sample_id="x")


def test_nonempty_diamond_still_parses_items():
    # The empty-file short-circuit must not disturb normal parsing of a file
    # with real DIAMOND rows.
    import tempfile

    sample_hit = (
        "Gene ID\tCAZy ID\t% Identical\tLength\tE Value\tBit Score\tGene Start\tGene End\n"
        "ULQ52457.1\tGH9\t98.7\t256\t1e-150\t320.5\t1\t256\n"
        "AFK20874.1\tGT1\t99.1\t310\t0.0\t410.2\t1\t310\n"
    )
    with tempfile.NamedTemporaryFile("w", suffix=".out", delete=False) as fh:
        fh.write(sample_hit)
        path = fh.name
    try:
        result = dbcan_diamond.parse(path, sample_id="sample1")
    finally:
        Path(path).unlink(missing_ok=True)

    assert not result.data.empty
    assert result.data["cazyme_family"].tolist() == ["GH9", "GT1"]
    assert (result.data["sample_id"] == "sample1").all()


def test_refseq_wp_accession_parses_as_accession():
    # Regression (10M run, CANONICAL_TABLES): the current CAZyDB emits
    # RefSeq protein subject IDs (WP_020529975.1|GH29) that the original
    # 342-hit grammar never saw. WP_ is an accession, not a format change —
    # the hit must parse, not fail the whole canonical build.
    assert dbcan_diamond.parse_cazy_id("WP_020529975.1|GH29") == (
        ["GH29"], "WP_020529975.1", "", "",
    )
    assert dbcan_diamond.parse_cazy_id("WP_020529969.1|GH29") == (
        ["GH29"], "WP_020529969.1", "", "",
    )