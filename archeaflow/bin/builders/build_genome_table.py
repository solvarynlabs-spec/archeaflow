#!/usr/bin/env python3
"""
build_genome_table.py — builds the canonical GENOME table.

Schema: docs/DATA_CONTRACTS.md "GENOME".

Sources (both required — a genome missing either input gets NA in that
tool's columns, but still gets a row; see common.py rule F):
  - QUAST transposed_report.tsv -> assembly_length, contig_count,
    gc_percent, n50, n75, l50, l75, largest_contig
  - CheckM2 quality_report.tsv  -> completeness, contamination,
    completeness_model_used

Deliberately does NOT pull genome_size/gc_content/total_contigs from
CheckM2 even though they duplicate QUAST's concepts — see
docs/DATA_CONTRACTS.md's "Deliberate design decision" note under
GENOME. Those stay in qc_table.tsv (build_qc_table.py) under
checkm2_-prefixed names instead.

Usage:
    python build_genome_table.py \\
        --quast-dir path/to/staged/quast \\
        --checkm2-dir path/to/staged/checkm2 \\
        --output genome_table.tsv

Directory layout expected (matches Nextflow's `stageAs: '<tool>/*'`
staging, same convention bin/merge_qc.py uses): one subdirectory per
sample under each --*-dir, named for the sample, containing that
tool's native output file.
"""

import argparse
import os
import sys

from typing import Dict, Optional

import pandas as pd
from builder_common import import_parser, iter_sample_files, load_id_manifest, source_file_label, write_canonical

quast = import_parser("quast")
checkm2 = import_parser("checkm2")

OUTPUT_COLUMNS = [
    "genome_id", "sample_id",
    "assembly_length", "contig_count", "gc_percent", "n50", "n75", "l50", "l75", "largest_contig",
    "completeness", "contamination", "completeness_model_used",
    "quast_source_file", "checkm2_source_file", "parser_versions",
]


def build(quast_dir: str, checkm2_dir: str,
          id_manifest: Optional[Dict[str, str]] = None) -> pd.DataFrame:
    quast_files = iter_sample_files(quast_dir, "*/transposed_report.tsv", id_manifest=id_manifest)
    checkm2_files = iter_sample_files(checkm2_dir, "*/quality_report.tsv", id_manifest=id_manifest)

    all_samples = sorted(set(quast_files) | set(checkm2_files))
    if not all_samples:
        raise ValueError(
            f"No samples found under quast_dir={quast_dir!r} or checkm2_dir={checkm2_dir!r}"
        )

    rows = []
    for sample_id in all_samples:
        row = {"genome_id": sample_id, "sample_id": sample_id}
        versions = []

        if sample_id in quast_files:
            qr = quast.parse(quast_files[sample_id], sample_id=sample_id)
            if qr.data.empty:
                pass  # tool ran, produced no usable row — leave NA, don't skip the sample
            else:
                d = qr.data.iloc[0]
                row["assembly_length"] = d.get("total_length")
                row["contig_count"] = d.get("n_contigs")
                row["gc_percent"] = d.get("gc_percent")
                row["n50"] = d.get("n50")
                row["n75"] = d.get("n75")
                row["l50"] = d.get("l50")
                row["l75"] = d.get("l75")
                row["largest_contig"] = d.get("largest_contig")
            row["quast_source_file"] = source_file_label(qr.source, id_manifest=id_manifest)
            versions.append(f"quast={qr.parser_version}")
        else:
            row["quast_source_file"] = pd.NA

        if sample_id in checkm2_files:
            cr = checkm2.parse(checkm2_files[sample_id], sample_id=sample_id)
            if not cr.data.empty:
                d = cr.data.iloc[0]
                row["completeness"] = d.get("completeness")
                row["contamination"] = d.get("contamination")
                row["completeness_model_used"] = d.get("completeness_model_used")
            row["checkm2_source_file"] = source_file_label(cr.source, id_manifest=id_manifest)
            versions.append(f"checkm2={cr.parser_version}")
        else:
            row["checkm2_source_file"] = pd.NA

        row["parser_versions"] = ";".join(versions)
        rows.append(row)

    df = pd.DataFrame(rows)
    for col in OUTPUT_COLUMNS:
        if col not in df.columns:
            df[col] = pd.NA
    return df[OUTPUT_COLUMNS]


def main():
    ap = argparse.ArgumentParser(description="Build the canonical GENOME table.")
    ap.add_argument("--quast-dir", required=True)
    ap.add_argument("--checkm2-dir", required=True)
    ap.add_argument("--id-manifest", default=None,
                    help="TSV of genome_id<TAB>staged_filename, written by the "
                         "Nextflow layer from each channel's meta map. When given, "
                         "genome identity comes from meta, never from a filename.")
    ap.add_argument("--output", "-o", default=None, help="Output TSV path (default: stdout)")
    args = ap.parse_args()

    df = build(args.quast_dir, args.checkm2_dir,

                   id_manifest=(load_id_manifest(args.id_manifest) if args.id_manifest else None))

    if args.output:
        write_canonical(df, args.output, sort_by=["genome_id"])
    else:
        df.sort_values("genome_id").to_csv(sys.stdout, sep="\t", index=False)


if __name__ == "__main__":
    main()
