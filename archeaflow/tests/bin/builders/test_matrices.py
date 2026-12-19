"""Tests for build_substrate_matrix.py and build_cazyme_matrix.py."""

import sys
from pathlib import Path

import pytest
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "bin" / "builders"))

import build_substrate_matrix
import build_cazyme_matrix
import build_sulfatase_matrix
import build_cgc_annotation_matrix
import build_cgc_summary_matrix

DBCAN_DIR = Path(__file__).parent / "test_data" / "dbcan"
SULFATASE_FIXTURE = Path(__file__).parent / "test_data" / "sulfatase"
CGC_SUMMARY_FIXTURE = Path(__file__).parent / "test_data" / "cgc_summary"


def test_substrate_matrix_uses_dbcan_substrate_field_and_excludes_dash():
    # Regression test for the current dbCAN-sub contract:
    # substrate assignments come from dbCANsub_hmm_results.tsv.
    # "-" means no substrate assignment and must not become a matrix column.
    df = build_substrate_matrix.build(str(DBCAN_DIR))

    assert "" not in df.columns
    assert "-" not in df.columns

    row1 = df.set_index("genome_id").loc["sample1"]
    assert row1["cellulose"] == 1
    assert row1["starch/glycogen"] == 1

    row2 = df.set_index("genome_id").loc["sample2"]
    assert row2["peptidoglycan"] == 1


def test_cazyme_matrix_family_level_counts():
    df = build_cazyme_matrix.build(str(DBCAN_DIR), level="cazyme_family")
    row = df.set_index("genome_id").loc["sample1"]
    assert row["GH1"] == 1
    assert row["GH13"] == 1
    assert row["GH3"] == 1
    assert row["GT2"] == 1

def test_cazyme_matrix_class_level_aggregates_subfamilies():
    df = build_cazyme_matrix.build(str(DBCAN_DIR), level="cazy_class")
    row = df.set_index("genome_id").loc["sample1"]
    assert row["GH"] == 3  # GH1 + GH13 + GH3 collapsed into one class column
    assert row["GT"] == 1

def test_cazyme_matrix_rejects_bad_level():
    with pytest.raises(ValueError):
        build_cazyme_matrix.build(str(DBCAN_DIR), level="not_a_real_level")

def test_cazyme_presence_absence_is_exactly_count_gt_zero():
    count = build_cazyme_matrix.build(
        str(DBCAN_DIR),
        level="cazyme_family",
    )
    pa = build_cazyme_matrix.build_presence_absence(count)

    assert list(pa.columns) == list(count.columns)
    assert pa["genome_id"].tolist() == count["genome_id"].tolist()

    for col in count.columns:
        if col == "genome_id":
            continue
        assert pa[col].tolist() == [
            int(v > 0) for v in count[col].tolist()
        ]

def test_cazyme_presence_absence_is_integer_zero_one():
    count = build_cazyme_matrix.build(
        str(DBCAN_DIR),
        level="cazyme_family",
    )
    pa = build_cazyme_matrix.build_presence_absence(count)

    for col in pa.columns:
        if col == "genome_id":
            continue
        assert str(pa[col].dtype).startswith("int")
        assert set(pa[col].unique()) <= {0, 1}

def test_sulfatase_presence_absence_is_exactly_count_gt_zero():
    count = build_sulfatase_matrix.build(
        str(SULFATASE_FIXTURE),
        level="sulfatase_subfamily_token",
    )
    pa = build_sulfatase_matrix.build_presence_absence(count)

    assert list(pa.columns) == list(count.columns)
    assert pa["genome_id"].tolist() == count["genome_id"].tolist()

    for col in count.columns:
        if col == "genome_id":
            continue
        assert pa[col].tolist() == [
            int(v > 0) for v in count[col].tolist()
        ]

def test_sulfatase_presence_absence_is_integer_zero_one():
    count = build_sulfatase_matrix.build(
        str(SULFATASE_FIXTURE),
        level="sulfatase_subfamily_token",
    )
    pa = build_sulfatase_matrix.build_presence_absence(count)

    for col in pa.columns:
        if col == "genome_id":
            continue
        assert str(pa[col].dtype).startswith("int")
        assert set(pa[col].unique()) <= {0, 1}

CGC_MULTINAMESPACE_FIXTURE = (
    Path(__file__).parent / "test_data" / "cgc_multinamespace"
)

def test_cgc_annotation_matrix_preserves_all_annotation_namespaces():
    df = build_cgc_annotation_matrix.build(
        str(CGC_MULTINAMESPACE_FIXTURE),
    )

    row = df.set_index("genome_id").loc["sample1"]

    assert row["CAZyme:GH97"]  == 2
    assert row["TC:5.B.1.3.2"] == 1
    assert row["TF:HTH_Mga"]   == 1
    assert row["STP:PTS_IIA"]  == 1
    assert row["Sulfatase:S1_64"] == 2
    assert row["Peptidase:M23"] == 1

def test_cgc_summary_matrix_aggregates_cluster_metrics():
    df = build_cgc_summary_matrix.build(
        str(CGC_SUMMARY_FIXTURE),
    )

    indexed = df.set_index("genome_id")

    sample1 = indexed.loc["sample1"]
    assert sample1["n_cgcs"] == 1
    assert sample1["total_genes"] == 3
    assert sample1["mean_genes_per_cgc"] == 3.0
    assert sample1["total_cazymes"] == 2
    assert sample1["total_tc"] == 1
    assert sample1["total_tf"] == 0
    assert sample1["total_stp"] == 1
    assert sample1["total_sulfatase"] == 0
    assert sample1["total_peptidase"] == 0
    assert sample1["mean_cgc_length_bp"] == 3863.0
    assert sample1["median_cgc_length_bp"] == 3863.0
    assert sample1["max_cgc_length_bp"] == 3863
    assert sample1["total_cgc_length_bp"] == 3863

    sample2 = indexed.loc["sample2"]
    assert sample2["n_cgcs"] == 1
    assert sample2["total_genes"] == 1
    assert sample2["mean_genes_per_cgc"] == 1.0
    assert sample2["total_cazymes"] == 1
    assert sample2["total_tc"] == 0
    assert sample2["total_tf"] == 0
    assert sample2["total_stp"] == 0
    assert sample2["total_sulfatase"] == 0
    assert sample2["total_peptidase"] == 0
    assert sample2["mean_cgc_length_bp"] == 770.0
    assert sample2["median_cgc_length_bp"] == 770.0
    assert sample2["max_cgc_length_bp"] == 770
    assert sample2["total_cgc_length_bp"] == 770

