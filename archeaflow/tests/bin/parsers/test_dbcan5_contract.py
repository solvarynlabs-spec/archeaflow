"""dbCAN 5.x output-contract tests for the three dbCAN parsers.

The fixtures in test_data/dbcan5/ are written to dbCAN 5.x's OWN declared
output contract, taken from the tool's source constants rather than from a
guess or from a 4.x-era example:

    overview.tsv              dbcan/constants/OverviewGenerator_constants.py
                              OVERVIEW_COLUMNS + the Substrate field the
                              overview generator aggregates
    cgc_standard_out.tsv      dbcan/constants/base_constants.py
                              CGC_ID_FIELD .. GENE_ANNOTATION_FIELD
    diamond.out.sulfatase     dbcan/constants/diamond_constants.py
                              SULFATLAS_COLUMN_NAMES

These are NOT a substitute for running dbCAN. They prove the parsers can
read the shape dbCAN 5.x declares it writes; only a real run proves dbCAN
writes that shape in practice. That distinction is recorded in
docs/RELEASES/ARCHAEAFLOW4_CORE_DATABASE_VALIDATION.md.
"""

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "bin" / "parsers"))

import dbcan_cgc       
import dbcan_overview    
import dbcan_sulfatase    

FIXTURES = Path(__file__).resolve().parent / "test_data" / "dbcan5"
GENOME = "GCA_900110615"


# --- overview.tsv -----------------------------------------------------------

def test_overview_parses_dbcan5_columns():
    # 5.x renamed the HMMER column to dbCAN_hmm. The parser keys on
    # "Recommend Results" and "Gene ID", both unchanged, so it is unaffected
    # -- asserted here so a future alias change cannot break it silently.
    result = dbcan_overview.parse(str(FIXTURES / "overview.tsv"), sample_id=GENOME)
    assert list(result.data.columns) == [
        "sample_id", "gene_id", "cazyme_family", "raw_cazyme_hit", "substrate"]
    assert set(result.data.gene_id) == {"1_1", "1_2"}


def test_overview_drops_rows_without_a_recommendation():
    # Gene 1_3 has "-" in Recommend Results (one tool only). It must not
    # become a CAZyme with an empty family.
    result = dbcan_overview.parse(str(FIXTURES / "overview.tsv"), sample_id=GENOME)
    assert "1_3" not in set(result.data.gene_id)


def test_overview_carries_the_substrate_field():
    result = dbcan_overview.parse(str(FIXTURES / "overview.tsv"), sample_id=GENOME)
    row = result.data[result.data.gene_id == "1_1"].iloc[0]
    assert row["cazyme_family"] == "GH13"
    assert row["substrate"] == "starch"


def test_overview_preserves_genome_identity():
    result = dbcan_overview.parse(str(FIXTURES / "overview.tsv"), sample_id=GENOME)
    assert set(result.data.sample_id) == {GENOME}


# --- cgc_standard_out.tsv ---------------------------------------------------

def test_cgc_parses_dbcan5_pipe_annotations():
    # 5.x keeps the "CAZyme|GH13" form in Gene Annotation and derives the
    # separate Gene Type column from it (CGCFinder.get_gene_type), so the
    # parser's split-on-"+"-then-"|" remains correct.
    result = dbcan_cgc.parse(str(FIXTURES / "cgc_standard_out.tsv"),
                             sample_id=GENOME, file_type="genes")
    assert result.data.shape[0] == 4
    assert set(result.data.annotation_type) == {"CAZyme", "TC", "STP"}


def test_cgc_splits_multi_annotation_genes():
    # "CAZyme|GH13_e123+STP|HTH_1" is one gene with two annotations.
    result = dbcan_cgc.parse(str(FIXTURES / "cgc_standard_out.tsv"),
                             sample_id=GENOME, file_type="genes")
    gene = result.data[result.data.gene_id == "1_4"]
    assert set(gene.annotation_type) == {"CAZyme", "STP"}


def test_cgc_strips_the_evalue_suffix_but_keeps_the_raw_token():
    result = dbcan_cgc.parse(str(FIXTURES / "cgc_standard_out.tsv"),
                             sample_id=GENOME, file_type="genes")
    row = result.data[(result.data.gene_id == "1_4")
                      & (result.data.annotation_type == "CAZyme")].iloc[0]
    assert row["annotation_hit"] == "GH13"
    assert row["raw_hit"] == "GH13_e123"


def test_cgc_ignores_null_annotated_genes():
    result = dbcan_cgc.parse(str(FIXTURES / "cgc_standard_out.tsv"),
                             sample_id=GENOME, file_type="genes")
    assert "1_3" not in set(result.data.gene_id)


def test_cgc_warns_about_non_cazyme_types_rather_than_dropping_them():
    result = dbcan_cgc.parse(str(FIXTURES / "cgc_standard_out.tsv"),
                             sample_id=GENOME, file_type="genes")
    assert any("Non" in w and "CAZyme" in w for w in result.warnings)

def test_cgc_membership_preserves_cgc_id_and_unannotated_genes():
    result = dbcan_cgc.parse(
        str(FIXTURES / "cgc_standard_out_membership.tsv"),
        sample_id=GENOME,
        file_type="membership",
    )
    
    import pandas as pd
    assert list(result.data.columns) == [
        "sample_id",
        "cgc_id",
        "gene_id",
        "gene_type",
        "contig_id",
        "gene_start",
        "gene_stop",
        "gene_strand",
        "gene_annotation",
    ]

    assert set(result.data["cgc_id"]) == {"CGC1", "CGC2"}
    assert "1_2" in set(result.data["gene_id"])
    assert "1_4" in set(result.data["gene_id"])

    row = result.data.loc[
        result.data["gene_id"] == "1_2"
    ].iloc[0]

    assert row["cgc_id"] == "CGC1"
    assert pd.isna(row["gene_annotation"])


def test_cgc_membership_preserves_coordinates():
    result = dbcan_cgc.parse(
        str(FIXTURES / "cgc_standard_out_membership.tsv"),
        sample_id=GENOME,
        file_type="membership",
    )

    row = result.data.loc[
        result.data["gene_id"] == "1_1"
    ].iloc[0]

    assert row["cgc_id"] == "CGC1"
    assert row["gene_start"] == 337
    assert row["gene_stop"] == 2799

# --- diamond.out.sulfatase --------------------------------------------------

def test_sulfatase_parses_dbcan5_diamond_output():
    # Regression for a real defect: `database` was a REQUIRED column, and
    # dbCAN 5.x writes no such column -- so this parser could not read any
    # real 5.x sulfatase output at all.
    result = dbcan_sulfatase.parse(str(FIXTURES / "diamond.out.sulfatase"),
                                   sample_id=GENOME)
    assert result.data.shape[0] == 2
    assert set(result.data.target_id) == {"1_1", "1_2"}


def test_sulfatase_does_not_invent_a_missing_database_field():
    # dbCAN 5.x searches sulfatlas_db.dmnd, so "SulfATLAS" would be a
    # defensible guess. The file does not say it, so the field stays absent.
    result = dbcan_sulfatase.parse(str(FIXTURES / "diamond.out.sulfatase"),
                                   sample_id=GENOME)
    assert "database" not in result.data.columns
    assert any("NOT inferred" in w for w in result.warnings)


def test_sulfatase_preserves_protein_identity():
    result = dbcan_sulfatase.parse(str(FIXTURES / "diamond.out.sulfatase"),
                                   sample_id=GENOME)
    assert set(result.data.sample_id) == {GENOME}


# ---------------------------------------------------------------------------
# Fixtures captured from a REAL dbCAN 5.1.2 run
# ---------------------------------------------------------------------------

# The fixtures above were constructed from the dbCAN *master* source. These
# were copied verbatim out of an actual `run_dbcan easy_substrate` run against
# a real ~5 GB database (macOS/Apple Silicon, dbCAN 5.1.2, pyhmmer 0.11.0).
#
# They differ from master in ways that matter, which is why both sets exist:
# a released version's observed behaviour outranks its source tree's
# constants when the two disagree.

REAL = Path(__file__).resolve().parent / "test_data" / "dbcan5_real"


def test_real_512_overview_has_no_substrate_column():
    """dbCAN 5.1.2's overview.tsv does NOT carry a Substrate column.

    Master's OverviewGenerator adds one, but only when the dbCAN-sub results
    contain a 'Substrate' column -- and 5.1.2's own dbCAN-sub search writes a
    different column set than its overview generator reads:

        WARNING - Missing columns in dbCANsub_hmm_results.tsv.
          Expected: ['Target Name', 'Subfam Name', 'Subfam EC', ...]
          Found:    ['HMM Name', 'HMM Length', 'Target Name', ...]

    So the substrate aggregation never runs. Consequence for ArcheaFlow:
    `cazyme_table.substrate` will be empty under 5.1.2, and substrate
    information has to come from substrate_prediction.tsv (which is
    CGC-level, not per-protein) instead.

    Observed on a zero-hit run; whether a CAZyme-positive run behaves the
    same is NOT yet established.
    """
    header = (REAL / "overview_empty.tsv").read_text().splitlines()[0].split("\t")
    assert header == ["Gene ID", "EC#", "dbCAN_hmm", "dbCAN_sub",
                      "DIAMOND", "#ofTools", "Recommend Results"]
    assert "Substrate" not in header


def test_overview_parser_handles_real_512_output_without_a_substrate_column():
    result = dbcan_overview.parse(str(REAL / "overview_empty.tsv"),
                                  sample_id=GENOME)
    # No hits is the correct answer for 3 short proteins -- and the parser
    # must say so explicitly rather than failing or inventing rows.
    assert result.data.shape[0] == 0
    assert any("substrate column" in w.lower() for w in result.warnings)
    assert any("no cazyme hits" in w.lower() for w in result.warnings)


def test_cgc_parser_handles_a_real_512_empty_cgc_file():
    result = dbcan_cgc.parse(str(REAL / "cgc_standard_out_empty.tsv"),
                             sample_id=GENOME, file_type="genes")
    assert result.data.shape[0] == 0
    assert result.warnings


def test_real_512_cgc_header_matches_the_expected_contract():
    # This one master got right: the header is exactly as predicted.
    header = (REAL / "cgc_standard_out_empty.tsv").read_text().splitlines()[0].split("\t")
    assert header == ["CGC#", "Gene Type", "Contig ID", "Protein ID",
                      "Gene Start", "Gene Stop", "Gene Strand", "Gene Annotation"]


def test_real_512_substrate_prediction_is_cgc_level_not_protein_level():
    # Recorded so nobody later mistakes this for a per-protein substrate
    # source: it is keyed on cgcid, not on protein_id.
    header = (REAL / "substrate_prediction_empty.tsv").read_text().splitlines()[0].split("\t")
    assert header[0] == "#cgcid"
    assert "protein" not in " ".join(header).lower()