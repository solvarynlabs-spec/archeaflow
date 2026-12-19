"""
Tests for bin/parsers/prodigal.py.

Establishes the pytest convention for this repo's Python layer (no
committed unit tests existed for bin/parsers/ or bin/builders/ before
this pass — see docs/AUDIT_REPORT.md). Run with:

    cd ArcheaFlow
    PYTHONPATH=bin/parsers pytest tests/bin/parsers/ -v

Fixture data lives in test_data/ alongside this file, same convention
as tests/subworkflows/local/*/test_data/.
"""

import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "bin" / "parsers"))
import prodigal  # noqa: E402

TEST_DATA = Path(__file__).parent / "test_data"


def test_valid_gff_parses_all_genes_with_sample_id():
    result = prodigal.parse(str(TEST_DATA / "sample1.prodigal.gff"), sample_id="sample1")
    assert len(result.data) == 3
    assert list(result.data["gene_id"]) == ["1_1", "1_2", "1_3"]
    assert (result.data["sample_id"] == "sample1").all()
    assert result.parser == "prodigal"
    assert result.warnings == []


def test_positional_and_derived_fields_preserved_not_dropped():
    result = prodigal.parse(str(TEST_DATA / "sample1.prodigal.gff"), sample_id="sample1")
    row = result.data.iloc[0]
    assert row["seq_id"] == "contig_1"
    assert row["start"] == 337
    assert row["end"] == 2799
    assert row["strand"] == "+"
    assert row["partial"] == "00"
    assert row["start_type"] == "ATG"
    assert "ID=1_1" in row["raw_attributes"]
    # start/end are coerced numeric (Rule: numeric fields aren't left as strings)
    assert pd.api.types.is_numeric_dtype(result.data["start"])


def test_score_column_is_not_duplicated():
    # Regression test: Prodigal's attributes column also carries its own
    # score= key, which previously collided with the native GFF score
    # column and broke pd.to_numeric. See prodigal.py's ATTRIBUTE_FIELDS
    # comment for the fix.
    result = prodigal.parse(str(TEST_DATA / "sample1.prodigal.gff"), sample_id="sample1")
    assert list(result.data.columns).count("score") == 1
    assert result.data["score"].tolist() == [246.7, 85.3, 12.1]


def test_sample_id_is_optional():
    result = prodigal.parse(str(TEST_DATA / "sample1.prodigal.gff"))
    assert "sample_id" not in result.data.columns
    assert len(result.data) == 3


def test_empty_file_returns_empty_frame_not_error(tmp_path):
    empty_gff = tmp_path / "empty.gff"
    empty_gff.write_text("# Sequence Data: seqnum=1;seqlen=100\n# Model Data: version=Prodigal.v2.6.3\n")
    result = prodigal.parse(str(empty_gff), sample_id="s")
    assert result.data.empty
    assert "No CDS features found" in result.warnings[0]
    # Rule G: empty result still has the right identity columns, not a
    # totally different/collapsed shape.
    assert "sample_id" in result.data.columns
    assert "gene_id" in result.data.columns


def test_missing_file_raises_filenotfounderror():
    with pytest.raises(FileNotFoundError):
        prodigal.parse("/no/such/path.gff", sample_id="s")


def test_malformed_line_is_skipped_with_warning(tmp_path):
    bad_gff = tmp_path / "bad.gff"
    bad_gff.write_text(
        "contig_1\tProdigal_v2.6.3\tCDS\t337\t2799\t246.7\t+\t0\n"  # missing attributes field
        "contig_1\tProdigal_v2.6.3\tCDS\t2864\t3599\t85.3\t-\t0\tID=1_2;partial=01\n"
    )
    result = prodigal.parse(str(bad_gff), sample_id="s")
    assert len(result.data) == 1  # the malformed row was skipped, not crashed on
    assert result.data.iloc[0]["gene_id"] == "1_2"
    assert any("expected 9 GFF3 fields" in w for w in result.warnings)


def test_missing_id_attribute_leaves_gene_id_empty_not_fabricated(tmp_path):
    no_id_gff = tmp_path / "no_id.gff"
    no_id_gff.write_text(
        "contig_1\tProdigal_v2.6.3\tCDS\t337\t2799\t246.7\t+\t0\tpartial=00;start_type=ATG\n"
    )
    result = prodigal.parse(str(no_id_gff), sample_id="s")
    assert result.data.iloc[0]["gene_id"] == ""
    assert any("no ID= attribute" in w for w in result.warnings)
