#!/usr/bin/env python3
"""
build_taxonomy_table.py — builds the canonical TAXONOMY table.

Schema: docs/DATA_CONTRACTS.md "TAXONOMY".

Source: GTDB-Tk summary.tsv ONLY, via bin/parsers/gtdbtk.py. Kraken2 is
deliberately excluded — see docs/ARCHITECTURE.md §7: it's a
contamination-screening QC signal, not a taxonomy assignment, and this
builder never lets it overwrite or blend with GTDB-Tk's call. If you're
looking for Kraken2's top-hit summary, that's in build_qc_table.py's
kraken2_top_taxon column, not here.

Usage:
    python build_taxonomy_table.py --gtdbtk-dir path/to/staged/gtdbtk --output taxonomy_table.tsv

Directory layout: one subdirectory per sample under --gtdbtk-dir,
containing `classify/gtdbtk.{bac120,ar53}.summary.tsv` (matches
modules/local/gtdbtk/main.nf's output layout).
"""

import argparse
import glob
import os
import sys

from typing import Dict, Optional

import pandas as pd
from builder_common import import_parser, load_id_manifest, write_canonical

gtdbtk = import_parser("gtdbtk")

OUTPUT_COLUMNS = [
    "genome_id", "sample_id", "classification",
    "domain", "phylum", "class", "order", "family", "genus", "species",
    "fastani_reference", "fastani_ani", "fastani_af",
    "classification_method", "msa_percent", "red_value", "note", "warnings",
    "source_tool", "parser", "parser_version",
]


def _find_summary_files(gtdbtk_dir: str, id_manifest: Optional[Dict[str, str]] = None) -> dict:
    """
    GTDB-Tk writes bac120 and/or ar53 summaries depending on what
    domain(s) it found — for ArcheaFlow's archaeal genomes this should
    always be ar53, but this doesn't assume that; it takes whichever
    summary file is present per sample (a genome shouldn't get zero
    rows just because it happened to classify as bacterial).
    """
    pattern = os.path.join(gtdbtk_dir, "*", "classify", "gtdbtk.*.summary.tsv")
    files = {}
    for path in sorted(glob.glob(pattern)):
        staged = os.path.basename(os.path.dirname(os.path.dirname(path)))
        if id_manifest is None:
            sample_id = staged
        else:
            sample_id = id_manifest.get(staged)
            if sample_id is None:
                raise ValueError(
                    f"Staged GTDB-Tk directory {staged!r} is not listed in the "
                    f"genome-id manifest. Refusing to guess its genome_id from a "
                    f"directory name. Known: {sorted(id_manifest)}"
                )
        files.setdefault(sample_id, path)  # first match wins if somehow both exist
    return files


def build(gtdbtk_dir: str,
          id_manifest: Optional[Dict[str, str]] = None) -> pd.DataFrame:
    files = _find_summary_files(gtdbtk_dir, id_manifest=id_manifest)
    if not files:
        raise ValueError(f"No gtdbtk.*.summary.tsv files found under {gtdbtk_dir!r}")

    frames = []
    for sample_id, path in files.items():
        result = gtdbtk.parse(path, sample_id=sample_id)
        if result.data.empty:
            continue
        df = result.data.copy()
        df["genome_id"] = sample_id
        df["source_tool"] = "GTDB-Tk"
        df["parser"] = result.parser
        df["parser_version"] = result.parser_version
        frames.append(df)

    if not frames:
        raise ValueError("All GTDB-Tk summaries parsed to zero rows — nothing to build.")

    combined = pd.concat(frames, ignore_index=True)
    for col in OUTPUT_COLUMNS:
        if col not in combined.columns:
            combined[col] = pd.NA
    return combined[OUTPUT_COLUMNS]


def main():
    ap = argparse.ArgumentParser(description="Build the canonical TAXONOMY table.")
    ap.add_argument("--gtdbtk-dir", required=True)
    ap.add_argument("--id-manifest", default=None,
                    help="TSV of genome_id<TAB>staged_filename, written by the "
                         "Nextflow layer from each channel's meta map. When given, "
                         "genome identity comes from meta, never from a filename.")
    ap.add_argument("--output", "-o", default=None)
    args = ap.parse_args()

    df = build(args.gtdbtk_dir,

                   id_manifest=(load_id_manifest(args.id_manifest) if args.id_manifest else None))

    if args.output:
        write_canonical(df, args.output, sort_by=["genome_id"])
    else:
        df.sort_values("genome_id").to_csv(sys.stdout, sep="\t", index=False)


if __name__ == "__main__":
    main()
