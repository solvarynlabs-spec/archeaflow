#!/usr/bin/env python3

"""
build_cgc_annotation_matrix.py — build the genome × CGC annotation matrix.

Source:
    dbCAN cgc_standard_out.tsv
    via bin/parsers/dbcan_cgc.py.

Contract:
    rows    = genome_id
    columns = annotation_type:annotation_hit
    values  = integer counts

All annotation namespaces are preserved exactly as emitted by the parser.
No cluster-level information is inferred here.

Genome identity is supplied by the ArcheaFlow ID manifest when available.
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


def build(
    dbcan_dir: str,
    id_manifest: Optional[Dict[str, str]] = None,
) -> pd.DataFrame:
    """
    Build the genome × CGC annotation count matrix.
    """

    files = iter_sample_files(
        dbcan_dir,
        f"*/{dbcan_cgc.CGC_GENES_FILENAME}",
        id_manifest=id_manifest,
    )

    if not files:
        raise ValueError(
            f"No {dbcan_cgc.CGC_GENES_FILENAME} files found under {dbcan_dir!r}"
        )

    per_genome = {}

    for genome_id, path in sorted(files.items()):
        result = dbcan_cgc.parse(
            path,
            sample_id=genome_id,
            file_type="genes",
        )

        df = result.data.copy()

        if df.empty:
            per_genome[genome_id] = {}
            continue

        required = {
            "annotation_type",
            "annotation_hit",
        }

        missing = required.difference(df.columns)
        if missing:
            raise ValueError(
                f"{genome_id}: CGC parser output missing required columns "
                f"{sorted(missing)}"
            )

        counts = {}

        for _, row in df.iterrows():
            annotation_type = str(row["annotation_type"]).strip()
            annotation_hit = str(row["annotation_hit"]).strip()

            if not annotation_type or not annotation_hit:
                continue

            token = f"{annotation_type}:{annotation_hit}"
            counts[token] = counts.get(token, 0) + 1

        per_genome[genome_id] = counts

    all_tokens = sorted(
        {
            token
            for counts in per_genome.values()
            for token in counts
        }
    )

    rows = []

    for genome_id in sorted(per_genome):
        row = {"genome_id": genome_id}
        counts = per_genome[genome_id]

        for token in all_tokens:
            row[token] = int(counts.get(token, 0))

        rows.append(row)

    if not rows:
        raise ValueError("CGC annotation matrix would be empty.")

    return pd.DataFrame(rows)


def main():
    ap = argparse.ArgumentParser(
        description="Build the genome × CGC annotation count matrix."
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
            "genome identity is taken from workflow metadata."
        ),
    )
    ap.add_argument("--output", "-o", default=None)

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
        write_canonical(
            df,
            args.output,
            sort_by=["genome_id"],
            stamp_run_id=False,
        )
    else:
        df.sort_values("genome_id").to_csv(
            sys.stdout,
            sep="\t",
            index=False,
        )


if __name__ == "__main__":
    main()
