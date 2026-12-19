"""Tests for the dialect-aware canonical TSV reader.

The fixtures here reproduce the three shapes observed in a real published run
directory, because the whole point of the module is that those shapes differ
and a reader that assumes one of them corrupts counts silently.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from ai_agent.errors import ParseError
from ai_agent.tsv import (
    TsvDialect,
    detect_dialect,
    identity_universe,
    parse_tsv_text,
    read_id_manifest,
    read_tsv,
)


# Real observed shapes -------------------------------------------------------

COMMENTED = (
    "# archeaflow cazyme count matrix; tier=resolved; level=cazy_subfamily\n"
    "genome_id\tAA1\tAA2\tAA3\n"
    "sample1\t1\t0\t2\n"
    "sample2\t0\t3\t1\n"
)

PLAIN = (
    "genome_id\tsample_id\tcategory\tcontig_id\tpeptide_family\n"
    "sample1\tsample1\tamp\tNZ_CP054707.1\t\n"
    "sample1\tsample2\tamp\tNZ_CP054708.1\tFLAVIV1\n"
)

# genome_ids.tsv has NO header row: it is the identity manifest that
# validate_canonical.py splits on the first tab with no header skip.
HEADERLESS = (
    "Guerrero_A5_2M\tGuerrero_A5_2M.mag\n"
    "sample1\tsample1\n"
    "sample1\tsample1.barrnap.gff\n"
)


# Dialect detection ---------------------------------------------------------


def test_detects_commented():
    rows = [r.split("\t") for r in COMMENTED.strip().split("\n")]
    assert detect_dialect(rows) is TsvDialect.COMMENTED


def test_detects_plain():
    rows = [r.split("\t") for r in PLAIN.strip().split("\n")]
    assert detect_dialect(rows) is TsvDialect.PLAIN


def test_empty_table_has_no_dialect():
    with pytest.raises(ParseError):
        detect_dialect([])


def test_comment_without_header_fails_closed():
    rows = [["# archeaflow cazyme count matrix; tier=resolved"]]
    with pytest.raises(ParseError):
        detect_dialect(rows)


# COMMENTED parsing ---------------------------------------------------------


def test_commented_dialect():
    table = parse_tsv_text(COMMENTED, path=Path("cazyme_matrix.tsv"))
    assert table.dialect is TsvDialect.COMMENTED
    assert table.header == ["genome_id", "AA1", "AA2", "AA3"]
    assert table.row_count == 2
    assert table.column_count == 4


def test_commented_keeps_provenance_text_uninterpreted():
    """The reader reports the comment; it does not parse tier/level out of it."""
    table = parse_tsv_text(COMMENTED, path=Path("cazyme_matrix.tsv"))
    assert table.provenance_comment == (
        "archeaflow cazyme count matrix; tier=resolved; level=cazy_subfamily"
    )


def test_commented_values():
    table = parse_tsv_text(COMMENTED, path=Path("cazyme_matrix.tsv"))
    assert table.values("AA2") == ["0", "3"]
    assert table.as_dicts()[0]["genome_id"] == "sample1"


# PLAIN parsing -------------------------------------------------------------


def test_plain_dialect_has_no_comment():
    table = parse_tsv_text(PLAIN, path=Path("amp_table.tsv"))
    assert table.dialect is TsvDialect.PLAIN
    assert table.provenance_comment is None
    assert table.header[0] == "genome_id"
    assert table.row_count == 2


def test_plain_preserves_empty_cells():
    """An empty cell is an unmeasured value and must stay empty, not vanish."""
    table = parse_tsv_text(PLAIN, path=Path("amp_table.tsv"))
    assert table.as_dicts()[0]["peptide_family"] == ""
    assert table.column_count == 5


# HEADERLESS parsing --------------------------------------------------------


def test_headerless_treats_first_line_as_data():
    table = parse_tsv_text(HEADERLESS, path=Path("genome_ids.tsv"), headerless=True)
    assert table.dialect is TsvDialect.HEADERLESS
    assert table.header is None
    assert table.row_count == 3


def test_headerless_never_keys_rows_by_name():
    """Positional keys would invent a schema the file does not declare."""
    table = parse_tsv_text(HEADERLESS, path=Path("genome_ids.tsv"), headerless=True)
    with pytest.raises(ParseError):
        table.as_dicts()


def test_headerless_column_lookup_raises():
    table = parse_tsv_text(HEADERLESS, path=Path("genome_ids.tsv"), headerless=True)
    with pytest.raises(ParseError):
        table.column_index("genome_id")


def test_identity_universe_from_file(tmp_path):
    f = tmp_path / "genome_ids.tsv"
    f.write_text(HEADERLESS, encoding="utf-8")
    assert identity_universe(f) == [
        "Guerrero_A5_2M",
        "sample1",
        "sample1",
    ]
    assert read_id_manifest(f).row_count == 3


def test_identity_universe_rejects_row_without_id(tmp_path):
    f = tmp_path / "genome_ids.tsv"
    f.write_text("sample1\tsample1\n\tsample2\n", encoding="utf-8")
    with pytest.raises(ParseError):
        identity_universe(f)


# Failure modes -------------------------------------------------------------


def test_missing_file_raises_parse_error(tmp_path):
    with pytest.raises(ParseError):
        read_tsv(tmp_path / "absent.tsv")


def test_empty_header_fails_closed():
    with pytest.raises(ParseError):
        parse_tsv_text("genome_id\t\tAA1\nsample1\t1\t2\n", path=Path("x.tsv"))


def test_unknown_column_raises_not_absent_value():
    """A missing column must not read as a missing measurement."""
    table = parse_tsv_text(PLAIN, path=Path("amp_table.tsv"))
    with pytest.raises(ParseError):
        table.values("no_such_column")


def test_trailing_newline_does_not_create_a_row():
    table = parse_tsv_text(COMMENTED + "\n", path=Path("cazyme_matrix.tsv"))
    assert table.row_count == 2


def test_ragged_row_keeps_its_own_width_and_is_flagged():
    """Ragged rows are reported as observed, never padded to the header."""
    table = parse_tsv_text("a\tb\tc\nx\ty\n", path=Path("ragged.tsv"))
    assert table.rows == [["x", "y"]]
    assert table.is_ragged is True
    assert table.ragged_rows == [1]


def test_uniform_table_is_not_ragged():
    table = parse_tsv_text("a\tb\nx\ty\nz\tw\n", path=Path("even.tsv"))
    assert table.is_ragged is False
    assert table.ragged_rows == []


def test_duplicate_header_fails_closed():
    """Duplicate names would collapse when rows are keyed by name."""
    with pytest.raises(ParseError):
        parse_tsv_text("genome_id\tgenome_id\nx\ty\n", path=Path("dup.tsv"))


def test_unnamed_header_column_fails_closed():
    with pytest.raises(ParseError):
        parse_tsv_text("genome_id\t\tAA1\nx\t1\t2\n", path=Path("unnamed.tsv"))


def test_blank_interior_lines_are_preserved(tmp_path):
    f = tmp_path / "t.tsv"
    f.write_text("a\tb\nx\ty\n\nz\tw\n", encoding="utf-8")
    table = read_tsv(f)
    assert table.row_count == 2
    assert table.rows[1] == ["z", "w"]


def test_table_reports_not_truncated_by_default():
    table = parse_tsv_text(PLAIN, path=Path("amp_table.tsv"))
    assert table.truncated is False