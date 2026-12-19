import sys
from pathlib import Path

import pandas as pd

BUILDERS_DIR = Path(__file__).resolve().parents[3] / "bin" / "builders"
sys.path.insert(0, str(BUILDERS_DIR))

from build_substrate_matrix import build


def write_dbcan_sub(path, rows):
    df = pd.DataFrame(
        rows,
        columns=[
            "Subfam Name",
            "Subfam Composition",
            "Subfam EC",
            "Substrate",
            "HMM Length",
            "Target Name",
            "Target Length",
            "i-Evalue",
            "HMM From",
            "HMM To",
            "Target From",
            "Target To",
            "Coverage",
            "HMM File Name",
        ],
    )
    df.to_csv(path, sep="\t", index=False)


def test_substrate_matrix_normalization_and_dedup(tmp_path):
    dbcan = tmp_path / "dbcan"

    sample1 = dbcan / "sample1"
    sample2 = dbcan / "sample2"
    sample3 = dbcan / "sample3"

    sample1.mkdir(parents=True)
    sample2.mkdir(parents=True)
    sample3.mkdir(parents=True)

    write_dbcan_sub(
        sample1 / "dbCANsub_hmm_results.tsv",
        [
            ["GH", "", "", "xylan;host glycan", "", "prot1", "", "", "", "", "", "", "", ""],
            ["GH", "", "", "xylan;host glycan", "", "prot1", "", "", "", "", "", "", "", ""],
            ["GH", "", "", "pectin", "", "prot2", "", "", "", "", "", "", "", ""],
            ["GH", "", "", "-", "", "prot3", "", "", "", "", "", "", "", ""],
            ["GH", "", "", "", "", "prot4", "", "", "", "", "", "", "", ""],
        ],
    )

    write_dbcan_sub(
        sample2 / "dbCANsub_hmm_results.tsv",
        [
            ["GH", "", "", "cellulose;beta-mannan", "", "prot5", "", "", "", "", "", "", "", ""],
            ["GH", "", "", "cellulose;beta-mannan", "", "prot5", "", "", "", "", "", "", "", ""],
            ["GH", "", "", "chitin;peptidoglycan", "", "prot6", "", "", "", "", "", "", "", ""],
        ],
    )

    # Genome retained even without a substrate result.
    # This tests the zero-filled genome contract.
    write_dbcan_sub(
        sample3 / "dbCANsub_hmm_results.tsv",
        [
            ["GH", "", "", "-", "", "prot7", "", "", "", "", "", "", "", ""],
        ],
    )

    result = build(str(dbcan))

    expected = pd.DataFrame(
        {
            "genome_id": ["sample1", "sample2", "sample3"],
            "beta-mannan": [0, 1, 0],
            "cellulose": [0, 1, 0],
            "chitin": [0, 1, 0],
            "host glycan": [1, 0, 0],
            "pectin": [1, 0, 0],
            "peptidoglycan": [0, 1, 0],
            "xylan": [1, 0, 0],
        }
    )

    # The builder may naturally order substrate columns differently;
    # compare deterministically by genome and column name.
    result = result.set_index("genome_id").sort_index(axis=1).sort_index()
    expected = expected.set_index("genome_id").sort_index(axis=1).sort_index()

    # pandas.unstack() names the resulting column axis "substrate".
    # The canonical TSV schema does not depend on this metadata.
    result.columns.name = None
    expected.columns.name = None

    pd.testing.assert_frame_equal(result, expected)


def test_semicolon_labels_are_split(tmp_path):
    dbcan = tmp_path / "dbcan"
    sample = dbcan / "sample1"
    sample.mkdir(parents=True)

    write_dbcan_sub(
        sample / "dbCANsub_hmm_results.tsv",
        [
            ["GH", "", "", "alpha-glucan;sucrose", "", "prot1", "", "", "", "", "", "", "", ""],
            ["GH", "", "", "xylan;beta-mannan;beta-galactan", "", "prot2", "", "", "", "", "", "", "", ""],
        ],
    )

    result = build(str(dbcan)).set_index("genome_id")

    assert result.loc["sample1", "alpha-glucan"] == 1
    assert result.loc["sample1", "sucrose"] == 1
    assert result.loc["sample1", "xylan"] == 1
    assert result.loc["sample1", "beta-mannan"] == 1
    assert result.loc["sample1", "beta-galactan"] == 1


def test_duplicate_hits_same_target_do_not_inflate_count(tmp_path):
    dbcan = tmp_path / "dbcan"
    sample = dbcan / "sample1"
    sample.mkdir(parents=True)

    write_dbcan_sub(
        sample / "dbCANsub_hmm_results.tsv",
        [
            ["GH", "", "", "chitin", "", "prot1", "", "", "", "", "", "", "", ""],
            ["GH", "", "", "chitin", "", "prot1", "", "", "", "", "", "", "", ""],
            ["GH", "", "", "chitin", "", "prot2", "", "", "", "", "", "", "", ""],
        ],
    )

    result = build(str(dbcan)).set_index("genome_id")

    assert result.loc["sample1", "chitin"] == 2


def test_manifest_staged_filename_maps_to_genome_id_not_to_itself(tmp_path):
    """
    Regression: the manifest is {staged_filename -> genome_id}. The primary
    resolution rule used to iterate the manifest KEYS and return the key, so a
    dbCAN directory staged as "sample1" resolved to the literal identity
    "sample1" instead of the biological genome_id the manifest declares —
    exactly the filesystem-derived identity the manifest exists to forbid.
    """
    dbcan = tmp_path / "dbcan"
    sample = dbcan / "sample1"
    sample.mkdir(parents=True)

    write_dbcan_sub(
        sample / "dbCANsub_hmm_results.tsv",
        [["GH", "", "", "chitin", "", "contig_1_1", "", "", "", "", "", "", "", ""]],
    )

    # Forward orientation, as load_id_manifest()/CANONICAL_TABLES produce it:
    # staged filename (including bare directory names) -> genome_id.
    manifest = {
        "sample1.faa": "GCA_900110615",
        "sample1": "GCA_900110615",
    }

    result = build(str(dbcan), id_manifest=manifest).set_index("genome_id")

    assert "sample1" not in result.index
    assert result.loc["GCA_900110615", "chitin"] == 1


def test_manifest_genome_id_keyed_manifest_still_resolves(tmp_path):
    """The reverse orientation (genome_id -> staged name) keeps resolving."""
    dbcan = tmp_path / "dbcan"
    sample = dbcan / "sample1"
    sample.mkdir(parents=True)

    write_dbcan_sub(
        sample / "dbCANsub_hmm_results.tsv",
        [["GH", "", "", "chitin", "", "contig_1_1", "", "", "", "", "", "", "", ""]],
    )

    manifest = {"GCA_900110615": "sample1"}

    result = build(str(dbcan), id_manifest=manifest).set_index("genome_id")

    assert result.loc["GCA_900110615", "chitin"] == 1


def test_unresolvable_staged_directory_fails_loudly(tmp_path):
    dbcan = tmp_path / "dbcan"
    sample = dbcan / "unknown_genome"
    sample.mkdir(parents=True)

    write_dbcan_sub(
        sample / "dbCANsub_hmm_results.tsv",
        [["GH", "", "", "chitin", "", "contig_1_1", "", "", "", "", "", "", "", ""]],
    )

    import pytest
    with pytest.raises(ValueError, match="Cannot resolve genome identity"):
        build(str(dbcan), id_manifest={"sample1.faa": "GCA_900110615"})
