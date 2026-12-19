"""
Tests for build_cgc_gene_table.

The cases here are the ones the evidence-semantics contract turns on, not a
happy path: a gene typed CAZyme that also carries a sulfatase, an unannotated
cluster member, and the family-notation rule. Each corresponds to a way the
table could be wrong while still looking plausible.
"""

import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "bin" / "builders"))
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "bin" / "parsers"))

from build_cgc_gene_table import (  # noqa: E402
    parse_annotation_cell,
    to_cazyme_family,
    describe_gene,
)


class TestAnnotationCell:
    def test_single_annotation(self):
        assert parse_annotation_cell("CAZyme|GH109_e7") == [("CAZYME", "GH109_e7")]

    def test_multiple_annotations_joined_by_plus(self):
        """
        The case the whole flag design exists for: reading only the first
        annotation would lose the sulfatase.
        """
        result = parse_annotation_cell("CAZyme|GH13_49+SULFATLAS|S1_8")
        assert result == [("CAZYME", "GH13_49"), ("SULFATLAS", "S1_8")]

    def test_unannotated_member_is_empty_not_an_error(self):
        """
        Unannotated cluster members arrive as pandas <NA>. `not cell` on <NA>
        raises TypeError, so this is checked explicitly: these rows are the
        ones the table preserves on purpose.
        """
        assert parse_annotation_cell(pd.NA) == []
        assert parse_annotation_cell(None) == []
        assert parse_annotation_cell("null") == []
        assert parse_annotation_cell("") == []

    def test_namespace_case_is_normalised(self):
        assert parse_annotation_cell("cazyme|GT2") == [("CAZYME", "GT2")]


class TestFamilyNotation:
    def test_ecami_cluster_is_stripped(self):
        assert to_cazyme_family("GH109_e7") == "GH109"
        assert to_cazyme_family("GT4_e2133") == "GT4"

    def test_official_subfamily_is_kept(self):
        """
        GH13_49 is a curated CAZy subfamily and comparable across genomes;
        _e7 is a dbCAN-sub clustering artifact and is not.
        """
        assert to_cazyme_family("GH13_49") == "GH13_49"
        assert to_cazyme_family("GH130_3") == "GH130_3"

    def test_bare_family_unchanged(self):
        assert to_cazyme_family("GT2") == "GT2"


def _row(**overrides):
    base = {
        "cgc_id": "CGC1", "gene_id": "NC_1_9", "contig_id": "NC_1",
        "gene_start": 100, "gene_stop": 400, "gene_strand": "+",
        "gene_type": "CAZyme", "gene_annotation": "CAZyme|GH109_e7",
    }
    base.update(overrides)
    return pd.Series(base)


class TestDescribeGene:
    def test_cazyme_flags(self):
        record = describe_gene(_row())
        assert record["is_cazyme"] is True
        assert record["is_sulfatase"] is False
        assert record["cazyme_family"] == "GH109"
        assert record["n_annotations"] == 1

    def test_dual_annotation_sets_both_flags(self):
        """
        gene_type is CAZyme, but the gene is also a sulfatase. Counting
        sulfatases from gene_type alone would miss it — the exact case the
        evidence-semantics contract calls out.
        """
        record = describe_gene(_row(gene_annotation="CAZyme|GH13_49+SULFATLAS|S1_8"))
        assert record["gene_type"] == "CAZyme"
        assert record["is_cazyme"] is True
        assert record["is_sulfatase"] is True
        assert record["cazyme_family"] == "GH13_49"
        assert record["sulfatase_token"] == "S1_8"
        assert record["n_annotations"] == 2

    def test_sulfatase_spelling_variants_both_accepted(self):
        """
        Released dbCAN 5.1.2 and its source tree disagree on SULFATLAS vs
        SULFATASE, the same discrepancy recorded for diamond.out.sulfatlas.
        """
        for namespace in ("SULFATLAS", "SULFATASE"):
            record = describe_gene(_row(gene_annotation=f"{namespace}|S1_8"))
            assert record["is_sulfatase"] is True, namespace

    def test_unannotated_member_is_a_row_with_no_flags(self):
        """
        A cluster member dbCAN did not type is part of the locus. It must be a
        row, with every flag False and gene_type empty — not a dropped record.
        """
        record = describe_gene(_row(gene_type=pd.NA, gene_annotation=pd.NA))
        assert record["gene_type"] == ""
        assert record["n_annotations"] == 0
        assert not any(record[f] for f in
                       ("is_cazyme", "is_transporter", "is_tf",
                        "is_stp", "is_sulfatase", "is_peptidase"))
        assert record["gene_id"] == "NC_1_9"

    def test_length_is_inclusive(self):
        record = describe_gene(_row(gene_start=100, gene_stop=400))
        assert record["gene_length_bp"] == 301

    def test_transporter_and_tf(self):
        assert describe_gene(_row(gene_annotation="TC|3.A.1.1.24"))["is_transporter"]
        assert describe_gene(_row(gene_annotation="TF|TrmB"))["is_tf"]
        assert describe_gene(_row(gene_annotation="STP|SBP_bac_1"))["is_stp"]
        assert describe_gene(_row(gene_annotation="PEPTIDASE|S8"))["is_peptidase"]

    def test_raw_annotation_is_preserved(self):
        """The source cell must survive unmodified, so nothing is unrecoverable."""
        cell = "CAZyme|GT66_e28+TC|9.B.142.3.15"
        record = describe_gene(_row(gene_annotation=cell))
        assert record["annotation_raw"] == cell
        assert record["cazyme_family"] == "GT66"
        assert record["is_transporter"] is True

    def test_missing_coordinates_leave_length_blank(self):
        """An unknown span is blank, not zero (AF-11)."""
        record = describe_gene(_row(gene_start=pd.NA, gene_stop=pd.NA))
        assert record["gene_length_bp"] == ""
        assert record["gene_start"] == ""
