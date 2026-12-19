#!/usr/bin/env python3
"""
build_gene_table.py — builds the canonical GENE table.

Schema: docs/DATA_CONTRACTS.md "GENE".

Source: Prodigal GFF, via bin/parsers/prodigal.py (the only gene-calling
parser in this pipeline — see docs/DATA_CONTRACTS.md's identity model
for why (sample_id, gene_id) is the real key, not gene_id alone).

`gene_length` and the canonical `gene_id` are computed here, not in the
parser — see docs/ARCHITECTURE.md §2 ("parsers preserve; builders shape").
The parser continues to emit Prodigal's native `ID=` value unmodified;
this builder translates it into the pipeline-wide canonical form. See
`to_canonical_gene_id()` for why that translation is necessary.

Usage:
    python build_gene_table.py --prodigal-dir path/to/staged/prodigal --output gene_table.tsv

Directory layout: flat *.prodigal.gff files, one per sample, named
`<sample_id>.prodigal.gff` (matches modules/local/prodigal/main.nf's
`${prefix}.gff` output convention).
"""

import argparse
import sys

from typing import Dict, Optional

import pandas as pd
from builder_common import import_parser, iter_sample_files, load_id_manifest, write_canonical

prodigal = import_parser("prodigal")

OUTPUT_COLUMNS = [
    "genome_id", "sample_id", "gene_id", "gff_id", "seq_id", "start", "end", "strand", "gene_length",
    "partial", "start_type", "rbs_motif", "rbs_spacer", "gc_cont", "conscore",
    "source_tool", "parser", "parser_version",
]


def to_canonical_gene_id(gff_id: str, seq_id: str, sample_id: str) -> str:
    """
    Translate Prodigal's GFF identifier into the canonical FASTA identifier.

    Prodigal emits two identifiers for the same gene, and they are not
    interchangeable:

        .gff  ID= attribute   "<contig_ordinal>_<n>"   e.g. "1_1079"
        .faa  FASTA header    "<seq_id>_<n>"           e.g. "NZ_CP054707.1_1079"

    The contig ordinal is positional — it restarts at 1 for every Prodigal
    run and carries no stable meaning outside that one file. The FASTA form
    is what every downstream consumer sees, because dbCAN, eggNOG-mapper and
    InterProScan all read the .faa, and `build_protein_table.py` reads it too.

    Using the GFF form here severed the (sample_id, gene_id) foreign key:
    zero of 18,009 gene rows joined to protein rows, and every CAZyme row was
    an orphan against this table. The FASTA form is the one we cannot change,
    so this table conforms to it.

    The `<n>` suffix is identical in both forms — it is Prodigal's gene index
    within the contig — so the translation is a substitution of the prefix,
    not a lookup or an inference. `seq_id` is already present on the same GFF
    row, which is what makes it deterministic.

    Raises ValueError on any ID that does not have the expected shape, rather
    than falling back to the raw value: a silently untranslated ID would join
    to nothing and look like a genuinely missing gene.
    """
    if not isinstance(gff_id, str) or "_" not in gff_id:
        raise ValueError(
            f"{sample_id}: Prodigal gene ID {gff_id!r} does not have the expected "
            f"'<contig_ordinal>_<index>' shape; cannot derive a canonical gene_id."
        )
    if not isinstance(seq_id, str) or not seq_id:
        raise ValueError(
            f"{sample_id}: gene {gff_id!r} has no seq_id; cannot derive a canonical gene_id."
        )

    _contig_ordinal, gene_index = gff_id.rsplit("_", 1)

    if not gene_index.isdigit():
        raise ValueError(
            f"{sample_id}: Prodigal gene ID {gff_id!r} does not end in a numeric "
            f"gene index; cannot derive a canonical gene_id."
        )

    return f"{seq_id}_{gene_index}"


def add_canonical_gene_ids(df: pd.DataFrame, sample_id: str) -> pd.DataFrame:
    """
    Move the parser's native ID into `gff_id` and put the canonical ID in `gene_id`.

    `gff_id` is retained rather than discarded because dbCAN's `cgc.gff` is
    derived from the Prodigal GFF handed to it, so CGC outputs reference genes
    by the ordinal form. Dropping it would make the future CGC builders
    unjoinable to this table.
    """
    df = df.copy()
    df["gff_id"] = df["gene_id"]
    df["gene_id"] = [
        to_canonical_gene_id(gff_id, seq_id, sample_id)
        for gff_id, seq_id in zip(df["gff_id"], df["seq_id"])
    ]

    duplicates = df["gene_id"].duplicated()
    if duplicates.any():
        offending = sorted(df.loc[duplicates, "gene_id"].unique())[:5]
        raise ValueError(
            f"{sample_id}: canonical gene_id is not unique within this genome "
            f"(first duplicates: {offending}). This means two contigs resolved to "
            f"the same seq_id, which breaks gene identity."
        )

    return df


def build(prodigal_dir: str,
          id_manifest: Optional[Dict[str, str]] = None) -> pd.DataFrame:
    files = iter_sample_files(prodigal_dir, "*.prodigal.gff", strip_suffixes=[".prodigal.gff"], id_manifest=id_manifest)
    if not files:
        raise ValueError(f"No *.prodigal.gff files found under {prodigal_dir!r}")

    frames = []
    for sample_id, path in files.items():
        result = prodigal.parse(path, sample_id=sample_id)
        df = result.data.copy()
        if df.empty:
            continue  # this sample had no predicted genes at all — nothing to add, not an error
        df = add_canonical_gene_ids(df, sample_id)
        df["genome_id"] = sample_id
        df["gene_length"] = df["end"] - df["start"] + 1
        df["source_tool"] = "Prodigal"
        df["parser"] = result.parser
        df["parser_version"] = result.parser_version
        frames.append(df)

    if not frames:
        raise ValueError("All Prodigal files parsed to zero genes — nothing to build.")

    combined = pd.concat(frames, ignore_index=True)
    for col in OUTPUT_COLUMNS:
        if col not in combined.columns:
            combined[col] = pd.NA
    return combined[OUTPUT_COLUMNS]


def main():
    ap = argparse.ArgumentParser(description="Build the canonical GENE table.")
    ap.add_argument("--prodigal-dir", required=True)
    ap.add_argument("--id-manifest", default=None,
                    help="TSV of genome_id<TAB>staged_filename, written by the "
                         "Nextflow layer from each channel's meta map. When given, "
                         "genome identity comes from meta, never from a filename.")
    ap.add_argument("--output", "-o", default=None)
    args = ap.parse_args()

    df = build(args.prodigal_dir,

                   id_manifest=(load_id_manifest(args.id_manifest) if args.id_manifest else None))

    if args.output:
        write_canonical(df, args.output, sort_by=["sample_id", "seq_id", "start"])
    else:
        df.sort_values(["sample_id", "seq_id", "start"]).to_csv(sys.stdout, sep="\t", index=False)


if __name__ == "__main__":
    main()