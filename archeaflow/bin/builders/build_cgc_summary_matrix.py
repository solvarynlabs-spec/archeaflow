#!/usr/bin/env python3

"""
build_cgc_summary_matrix.py — genome × CGC structural/annotation summary.

Source:
    dbCAN cgc_standard_out.tsv

Parser views:
    file_type="membership" -> all genes belonging to each CGC
    file_type="genes"      -> annotated CGC evidence

Contract:
    rows    = genome_id
    columns = aggregate CGC metrics
    values  = numeric summary statistics
"""

import argparse
import sys
from typing import Dict, Optional

import pandas as pd

from builder_common import (
    iter_sample_files,
    load_id_manifest,
    write_canonical,
    import_parser,
)

dbcan_cgc = import_parser("dbcan_cgc")


OUTPUT_COLUMNS = [
    "genome_id",
    "n_cgcs",
    "total_genes",
    "mean_genes_per_cgc",
    "total_cazymes",
    "total_tc",
    "total_tf",
    "total_stp",
    "total_sulfatase",
    "total_peptidase",
    "mean_cgc_length_bp",
    "median_cgc_length_bp",
    "max_cgc_length_bp",
    "total_cgc_length_bp",
]


def _lengths_by_cgc(membership: pd.DataFrame) -> pd.Series:
    """Return one genomic span per CGC."""
    valid = membership.dropna(
        subset=["cgc_id", "gene_start", "gene_stop"]
    ).copy()

    if valid.empty:
        return pd.Series(dtype="float64")

    valid["gene_start"] = pd.to_numeric(
        valid["gene_start"],
        errors="coerce",
    )
    valid["gene_stop"] = pd.to_numeric(
        valid["gene_stop"],
        errors="coerce",
    )

    valid = valid.dropna(
        subset=["gene_start", "gene_stop"]
    )

    if valid.empty:
        return pd.Series(dtype="float64")

    return (
        valid.groupby("cgc_id")
        .apply(
            lambda g: float(
                g["gene_stop"].max()
                - g["gene_start"].min()
                + 1
            ),
            include_groups=False,
        )
        .astype(float)
    )


def _annotation_totals(
    dbcan_dir: str,
    genome_id: str,
    gene_path: str,
) -> Dict[str, int]:
    """Aggregate typed annotation evidence for one genome."""
    result = dbcan_cgc.parse(
        gene_path,
        sample_id=genome_id,
        file_type="genes",
    )

    data = result.data

    totals = {
        "total_cazymes": 0,
        "total_tc": 0,
        "total_tf": 0,
        "total_stp": 0,
        "total_sulfatase": 0,
        "total_peptidase": 0,
    }

    if data.empty:
        return totals

    type_map = {
        "CAZYME": "total_cazymes",
        "TC": "total_tc",
        "TF": "total_tf",
        "STP": "total_stp",
        "SULFATLAS": "total_sulfatase",
        "SULFATASE": "total_sulfatase",
        "PEPTIDASE": "total_peptidase",
    }

    normalized = data["annotation_type"].astype(str).str.strip()

    for annotation_type, output_column in type_map.items():
        totals[output_column] += int(
            normalized.str.upper().eq(annotation_type).sum()
        )

    return totals


def build(
    dbcan_dir: str,
    id_manifest: Optional[Dict[str, str]] = None,
) -> pd.DataFrame:
    """Build the canonical genome × CGC summary matrix."""

    files = iter_sample_files(
        dbcan_dir,
        f"*/{dbcan_cgc.CGC_GENES_FILENAME}",
        id_manifest=id_manifest,
    )

    if not files:
        raise ValueError(
            f"No {dbcan_cgc.CGC_GENES_FILENAME} files found under {dbcan_dir!r}"
        )

    rows = []

    for genome_id, path in sorted(files.items()):
        membership_result = dbcan_cgc.parse(
            path,
            sample_id=genome_id,
            file_type="membership",
        )

        membership = membership_result.data.copy()

        if membership.empty:
            row = {
                "genome_id": genome_id,
                "n_cgcs": 0,
                "total_genes": 0,
                "mean_genes_per_cgc": pd.NA,
                "total_cazymes": 0,
                "total_tc": 0,
                "total_tf": 0,
                "total_stp": 0,
                "total_sulfatase": 0,
                "total_peptidase": 0,
                "mean_cgc_length_bp": pd.NA,
                "median_cgc_length_bp": pd.NA,
                "max_cgc_length_bp": pd.NA,
                "total_cgc_length_bp": 0,
            }
            rows.append(row)
            continue

        cgc_gene_counts = (
            membership.groupby("cgc_id")["gene_id"]
            .nunique()
        )

        lengths = _lengths_by_cgc(membership)

        annotation_totals = _annotation_totals(
            dbcan_dir,
            genome_id,
            path,
        )

        row = {
            "genome_id": genome_id,
            "n_cgcs": int(cgc_gene_counts.size),
            "total_genes": int(
                membership["gene_id"].nunique()
            ),
            "mean_genes_per_cgc": round(
                float(cgc_gene_counts.mean()),
                3,
            ),
            **annotation_totals,
        }

        if lengths.empty:
            row.update(
                {
                    "mean_cgc_length_bp": pd.NA,
                    "median_cgc_length_bp": pd.NA,
                    "max_cgc_length_bp": pd.NA,
                    "total_cgc_length_bp": pd.NA,
                }
            )
        else:
            row.update(
                {
                    "mean_cgc_length_bp": round(
                        float(lengths.mean()),
                        1,
                    ),
                    "median_cgc_length_bp": float(
                        lengths.median()
                    ),
                    "max_cgc_length_bp": float(
                        lengths.max()
                    ),
                    "total_cgc_length_bp": float(
                        lengths.sum()
                    ),
                }
            )

        rows.append(row)

    result = pd.DataFrame(rows)

    # Ensure every canonical column exists.
    for column in OUTPUT_COLUMNS:
        if column not in result.columns:
            result[column] = pd.NA

    result = result[OUTPUT_COLUMNS]

    result = result.sort_values(
        "genome_id"
    ).reset_index(drop=True)

    return result


def main():
    ap = argparse.ArgumentParser(
        description="Build the genome × CGC summary matrix."
    )

    ap.add_argument(
        "--dbcan-dir",
        required=True,
        help="Directory containing staged per-genome dbCAN outputs.",
    )

    ap.add_argument(
        "--id-manifest",
        default=None,
        help=(
            "TSV of genome_id<TAB>staged_filename. When supplied, "
            "genome identity comes from workflow metadata."
        ),
    )

    ap.add_argument(
        "--output",
        "-o",
        default=None,
    )

    args = ap.parse_args()

    id_manifest = (
        load_id_manifest(args.id_manifest)
        if args.id_manifest
        else None
    )

    df = build(
        args.dbcan_dir,
        id_manifest=id_manifest,
    )

    if args.output:
        write_canonical(df, args.output, sort_by=["genome_id"])
        with open(args.output) as handle:
            body = handle.read()
        with open(args.output, "w") as handle:
            handle.write("# archeaflow cgc summary matrix; "
                         "absent aggregates are NA, not zero\n")
            handle.write(body)
    else:
        df.to_csv(
            sys.stdout,
            sep="\t",
            index=False,
        )


if __name__ == "__main__":
    main()
