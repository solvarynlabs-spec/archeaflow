#!/usr/bin/env python3

import argparse
import sys
from pathlib import Path

import pandas as pd


ONE_ROW_PER_GENOME = {
    "cazyme_matrix.tsv",
    "genome_table.tsv",
    "qc_table.tsv",
    "substrate_matrix.tsv",
}

LONG_TABLES = {
    "cazyme_table.tsv",
    "gene_table.tsv",
    "protein_table.tsv",
}

MATRIX_TABLES = {
    "cazyme_matrix.tsv",
    "substrate_matrix.tsv",
}


def fail(message: str) -> None:
    raise ValueError(message)


def read_table(path: Path) -> pd.DataFrame:
    if not path.exists():
        fail(f"Missing canonical table: {path.name}")

    df = pd.read_csv(path, sep="\t")

    if "genome_id" not in df.columns:
        fail(f"{path.name}: missing required genome_id column")

    return df


def audit(canonical_dir: Path, expected_genomes: set[str]) -> None:
    files = sorted(canonical_dir.glob("*.tsv"))

    if not files:
        fail(f"No TSV files found in {canonical_dir}")

    tables = {}

    for path in files:
        tables[path.name] = read_table(path)

    print("=== CANONICAL DATA CONTRACT AUDIT ===")
    print(f"Directory: {canonical_dir}")
    print(f"Expected genomes: {len(expected_genomes)}")
    print(f"Genome IDs: {', '.join(sorted(expected_genomes))}")
    print()

    # ---------- common genome identity ----------
    for name, df in tables.items():
        ids = set(df["genome_id"].astype(str))

        unknown = ids - expected_genomes
        missing = expected_genomes - ids

        if unknown:
            fail(
                f"{name}: unexpected genome IDs: "
                f"{sorted(unknown)}"
            )

        if missing:
            fail(
                f"{name}: missing genome IDs: "
                f"{sorted(missing)}"
            )

        print(
            f"[PASS] {name}: "
            f"rows={len(df)}, unique_genomes={df['genome_id'].nunique()}"
        )

    print()

    # ---------- one row per genome ----------
    for name in sorted(ONE_ROW_PER_GENOME):
        if name not in tables:
            fail(f"Required one-row-per-genome table missing: {name}")

        df = tables[name]

        if df["genome_id"].duplicated().any():
            dup = sorted(
                df.loc[
                    df["genome_id"].duplicated(keep=False),
                    "genome_id",
                ].astype(str).unique()
            )
            fail(
                f"{name}: duplicate genome rows: {dup}"
            )

        if len(df) != len(expected_genomes):
            fail(
                f"{name}: expected {len(expected_genomes)} rows, "
                f"found {len(df)}"
            )

        print(f"[PASS] {name}: exactly one row per genome")

    print()

    # ---------- long tables ----------
    for name in sorted(LONG_TABLES):
        if name not in tables:
            fail(f"Required long table missing: {name}")

        df = tables[name]

        counts = df.groupby("genome_id").size()

        zero = sorted(expected_genomes - set(counts.index))
        if zero:
            fail(
                f"{name}: genomes with zero rows: {zero}"
            )

        print(
            f"[PASS] {name}: long-table cardinality "
            f"(rows={len(df)})"
        )

    print()

    # ---------- matrix checks ----------
    for name in sorted(MATRIX_TABLES):
        if name not in tables:
            fail(f"Required matrix table missing: {name}")

        df = tables[name]
        value_cols = [c for c in df.columns if c != "genome_id"]

        if not value_cols:
            fail(f"{name}: no matrix value columns")

        if df[value_cols].isnull().any().any():
            fail(f"{name}: contains NA values")

        for col in value_cols:
            numeric = pd.to_numeric(df[col], errors="coerce")

            if numeric.isnull().any():
                fail(
                    f"{name}: non-numeric values in column '{col}'"
                )

            if (numeric < 0).any():
                fail(
                    f"{name}: negative values in column '{col}'"
                )

        print(
            f"[PASS] {name}: numeric non-negative matrix "
            f"({len(value_cols)} value columns)"
        )

    print()

    # ---------- substrate-specific checks ----------
    substrate = tables["substrate_matrix.tsv"]

    bad_substrate_names = [
        col
        for col in substrate.columns
        if col != "genome_id"
        and (
            ";" in col
            or "\t" in col
            or col.strip() != col
            or not col
        )
    ]

    if bad_substrate_names:
        fail(
            "substrate_matrix.tsv: malformed substrate column names: "
            f"{bad_substrate_names}"
        )

    print(
        f"[PASS] substrate_matrix.tsv: "
        f"{len(substrate.columns) - 1} substrate categories"
    )

    print()
    print("AUDIT RESULT: PASS")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Audit ArcheaFlow canonical data contracts."
    )

    parser.add_argument(
        "--canonical",
        required=True,
        help="Canonical output directory.",
    )

    parser.add_argument(
        "--genomes",
        required=True,
        help="Comma-separated expected genome IDs.",
    )

    args = parser.parse_args()

    canonical_dir = Path(args.canonical)
    expected_genomes = {
        x.strip()
        for x in args.genomes.split(",")
        if x.strip()
    }

    try:
        audit(canonical_dir, expected_genomes)
    except Exception as exc:
        print(f"AUDIT RESULT: FAIL\nERROR: {exc}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
