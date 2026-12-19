import sys
from pathlib import Path

import pandas as pd
import pytest

AUDIT_DIR = Path(__file__).resolve().parents[3] / "bin" / "audit"
sys.path.insert(0, str(AUDIT_DIR))

from audit_canonical import audit


GENOMES = {"sample1", "sample2", "sample3"}


def write_tsv(path, df):
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(path, sep="\t", index=False)


def make_valid_canonical(root):
    write_tsv(
        root / "cazyme_matrix.tsv",
        pd.DataFrame({
            "genome_id": sorted(GENOMES),
            "GH1": [1, 2, 0],
            "GT2": [3, 1, 4],
        }),
    )

    write_tsv(
        root / "genome_table.tsv",
        pd.DataFrame({
            "genome_id": sorted(GENOMES),
            "assembly_length": [1000, 1100, 1200],
        }),
    )

    write_tsv(
        root / "qc_table.tsv",
        pd.DataFrame({
            "genome_id": sorted(GENOMES),
            "pass": [True, True, True],
        }),
    )

    write_tsv(
        root / "substrate_matrix.tsv",
        pd.DataFrame({
            "genome_id": sorted(GENOMES),
            "alpha-glucan": [1, 0, 2],
            "host glycan": [0, 1, 0],
        }),
    )

    write_tsv(
        root / "gene_table.tsv",
        pd.DataFrame({
            "genome_id": ["sample1", "sample1", "sample2", "sample3"],
            "gene_id": ["g1", "g2", "g3", "g4"],
        }),
    )

    write_tsv(
        root / "protein_table.tsv",
        pd.DataFrame({
            "genome_id": ["sample1", "sample2", "sample3"],
            "protein_id": ["p1", "p2", "p3"],
        }),
    )

    write_tsv(
        root / "cazyme_table.tsv",
        pd.DataFrame({
            "genome_id": ["sample1", "sample2", "sample3"],
            "family": ["GH1", "GT2", "GH5"],
        }),
    )


def test_valid_canonical_dataset_passes(tmp_path, capsys):
    root = tmp_path / "canonical"
    make_valid_canonical(root)

    audit(root, GENOMES)

    captured = capsys.readouterr()
    assert "AUDIT RESULT: PASS" in captured.out


def test_duplicate_genome_row_is_rejected(tmp_path):
    root = tmp_path / "canonical"
    make_valid_canonical(root)

    df = pd.read_csv(root / "qc_table.tsv", sep="\t")
    df = pd.concat([df, df.iloc[[0]]], ignore_index=True)
    df.to_csv(root / "qc_table.tsv", sep="\t", index=False)

    with pytest.raises(ValueError, match="duplicate genome rows"):
        audit(root, GENOMES)


def test_unknown_genome_is_rejected(tmp_path):
    root = tmp_path / "canonical"
    make_valid_canonical(root)

    df = pd.read_csv(root / "genome_table.tsv", sep="\t")
    df.loc[0, "genome_id"] = "unknown_genome"
    df.to_csv(root / "genome_table.tsv", sep="\t", index=False)

    with pytest.raises(ValueError, match="unexpected genome IDs"):
        audit(root, GENOMES)


def test_non_numeric_matrix_is_rejected(tmp_path):
    root = tmp_path / "canonical"
    make_valid_canonical(root)

    df = pd.read_csv(root / "substrate_matrix.tsv", sep="\t")
    df["alpha-glucan"] = df["alpha-glucan"].astype(object)
    df.loc[0, "alpha-glucan"] = "bad"
    df.to_csv(root / "substrate_matrix.tsv", sep="\t", index=False)

    with pytest.raises(ValueError, match="non-numeric values"):
        audit(root, GENOMES)


def test_malformed_substrate_name_is_rejected(tmp_path):
    root = tmp_path / "canonical"
    make_valid_canonical(root)

    df = pd.read_csv(root / "substrate_matrix.tsv", sep="\t")
    df["xylan;host glycan"] = [1, 0, 1]
    df.to_csv(root / "substrate_matrix.tsv", sep="\t", index=False)

    with pytest.raises(ValueError, match="malformed substrate column names"):
        audit(root, GENOMES)
