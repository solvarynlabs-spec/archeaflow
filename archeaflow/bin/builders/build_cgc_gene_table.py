#!/usr/bin/env python3
"""
build_cgc_gene_table.py — per-gene CGC membership and genomic architecture.

One row per gene belonging to a CAZyme Gene Cluster, with coordinates, strand
and derived annotation flags. This is the table that makes a CGC a genomic
NEIGHBOURHOOD rather than a count: cgc_annotation_matrix and
cgc_summary_matrix are both genome-level aggregates, so neither can answer
"what does this cluster look like" or "is this sulfatase inside a CGC".


Unannotated genes are kept
--------------------------
dbCAN types only the signature genes — CAZyme, TC, TF, STP, Sulfatase,
Peptidase — and leaves the rest as null. Those nulls are members of the
cluster and part of its structure, so they are rows here with gene_type
empty. Dropping them would silently shorten every locus: 18 of sample4's 62
clustered genes carry no annotation.


EVIDENCE SEMANTICS — CAZyme AND SULFATASE ANNOTATIONS
-----------------------------------------------------
This table contains multiple annotation evidence paths that must remain
semantically distinct.

1. CGC-level dbCAN annotation

   `gene_type` is dbCAN's primary gene-type assignment in the CGC context.
   It is not a complete representation of every annotation associated with
   the gene.

2. Derived CGC annotation flags

   `is_cazyme` is derived from the dbCAN CGC annotation context and indicates
   that the gene was typed as a CAZyme in that context.

   `is_sulfatase` is derived from the complete CGC annotation field rather
   than from `gene_type` alone. This is necessary because a gene may have
   `gene_type = CAZyme` while simultaneously carrying a sulfatase annotation.

3. Canonical CAZyme evidence

   The canonical `cazyme_table` represents the ArcheaFlow CAZyme evidence
   obtained through its configured CAZyme annotation workflow.

   It is a separate observation from the CGC-level dbCAN `is_cazyme` call.

These evidence paths must not be silently reconciled. Differences between CGC
`is_cazyme` and canonical `cazyme_table` are retained as observations rather
than treated as errors — the canonical table is a union across DIAMOND, HMMER
and dbCAN-sub, while the CGC context uses dbCAN's own typing, so neither is a
subset of the other by construction.

Similarly, sulfatase detection uses the full CGC annotation content and is not
inferred solely from `gene_type`.

Worked example, from the reference run: NC_013922.1_1157 carries
`CAZyme|GH13_49+SULFATLAS|S1_8`. Its `gene_type` is CAZyme. Counting
sulfatases from `gene_type` alone would miss it; `is_sulfatase` does not.


Family notation
---------------
`cazyme_family` follows the canonical rule (schema 0.6.0): official CAZy
subfamilies retained (GH13_49), dbCAN-sub eCAMI clusters stripped
(GH109_e7 -> GH109). `annotation_raw` preserves the source cell unmodified, so
nothing is lost.

Usage:
    build_cgc_gene_table.py --dbcan-dir annotation/dbcan \\
        --output canonical/cgc_gene_table.tsv
"""

import argparse
import re
import sys
from typing import Dict, List, Optional

import pandas as pd

from builder_common import (
    iter_sample_files,
    load_id_manifest,
    write_canonical,
    import_parser,
)

dbcan_cgc = import_parser("dbcan_cgc")

# Same rule as the CAZYME layer: an eCAMI cluster suffix is a dbCAN-sub
# artifact with no cross-genome meaning, while an official CAZy subfamily is a
# curated, comparable feature.
ECAMI_SUFFIX_RE = re.compile(r"_e\d+$")

# Annotation namespaces as dbCAN writes them in the Gene Annotation cell.
# SULFATLAS and SULFATASE are both accepted: the released 5.1.2 and its source
# tree disagree on the spelling, the same discrepancy already recorded for
# diamond.out.sulfatlas in modules/local/dbcan/main.nf.
NAMESPACE_FLAGS = {
    "is_cazyme":      {"CAZYME"},
    "is_transporter": {"TC"},
    "is_tf":          {"TF"},
    "is_stp":         {"STP"},
    "is_sulfatase":   {"SULFATLAS", "SULFATASE"},
    "is_peptidase":   {"PEPTIDASE"},
}

OUTPUT_COLUMNS = [
    "genome_id", "cgc_id", "gene_id", "contig_id",
    "gene_start", "gene_stop", "gene_length_bp", "gene_strand",
    "gene_type", "n_annotations",
    "is_cazyme", "is_transporter", "is_tf", "is_stp",
    "is_sulfatase", "is_peptidase",
    "cazyme_family", "sulfatase_token",
    "annotation_raw",
    "source_tool", "parser", "parser_version",
    # run_id is NOT listed here. write_canonical() stamps it only when the
    # column is absent, so declaring it would create an empty column and
    # silently suppress the stamping.
]


def parse_annotation_cell(cell: str) -> List[tuple]:
    """
    Split a Gene Annotation cell into (namespace, token) pairs.

    The cell format is TYPE|HIT, with several joined by '+':

        CAZyme|GH109_e7
        CAZyme|GH13_49+SULFATLAS|S1_8

    A gene carrying two annotations produces two pairs. Reading only the first
    would lose the sulfatase in the second example, which is the case this
    table exists to make visible.
    """
    # pd.isna first: `not cell` on a pandas <NA> raises TypeError rather than
    # returning a boolean, and <NA> is precisely what an unannotated cluster
    # member carries — the rows this table exists to preserve.
    if cell is None or pd.isna(cell):
        return []
    if str(cell).strip().lower() in {"", "nan", "null", "none", "-"}:
        return []

    pairs = []
    for segment in str(cell).split("+"):
        segment = segment.strip()
        if "|" not in segment:
            continue
        namespace, _, token = segment.partition("|")
        namespace, token = namespace.strip(), token.strip()
        if namespace and token:
            pairs.append((namespace.upper(), token))
    return pairs


def to_cazyme_family(token: str) -> str:
    """Canonical family notation: eCAMI stripped, official subfamily kept."""
    return ECAMI_SUFFIX_RE.sub("", token.strip())


def describe_gene(row: pd.Series) -> dict:
    """Build one output row from one membership record."""
    annotations = parse_annotation_cell(row.get("gene_annotation"))
    namespaces = {namespace for namespace, _ in annotations}

    cazyme_families = [to_cazyme_family(token)
                       for namespace, token in annotations if namespace == "CAZYME"]
    sulfatase_tokens = [token for namespace, token in annotations
                        if namespace in NAMESPACE_FLAGS["is_sulfatase"]]

    start = row.get("gene_start")
    stop = row.get("gene_stop")
    length = ""
    if pd.notna(start) and pd.notna(stop):
        length = int(abs(int(stop) - int(start)) + 1)

    def clean(value):
        return "" if pd.isna(value) else str(value)

    record = {
        "cgc_id": clean(row.get("cgc_id")),
        "gene_id": clean(row.get("gene_id")),
        "contig_id": clean(row.get("contig_id")),
        "gene_start": "" if pd.isna(start) else int(start),
        "gene_stop": "" if pd.isna(stop) else int(stop),
        "gene_length_bp": length,
        "gene_strand": clean(row.get("gene_strand")),
        # dbCAN's own primary call. Empty for a cluster member it did not type,
        # which is a real state and not a missing value.
        "gene_type": clean(row.get("gene_type")),
        "n_annotations": len(annotations),
        # Multiple families are joined rather than reduced: a gene annotated
        # with two CAZyme families has two, and picking one would be a choice
        # this table has no basis to make.
        "cazyme_family": ";".join(sorted(set(cazyme_families))),
        "sulfatase_token": ";".join(sorted(set(sulfatase_tokens))),
        "annotation_raw": clean(row.get("gene_annotation")),
    }

    for flag, accepted in NAMESPACE_FLAGS.items():
        record[flag] = bool(namespaces & accepted)

    return record


def build(dbcan_dir: str, id_manifest: Optional[Dict[str, str]] = None) -> pd.DataFrame:
    """Build the per-gene CGC table across all genomes."""
    files = iter_sample_files(dbcan_dir, f"*/{dbcan_cgc.CGC_GENES_FILENAME}",
                              id_manifest=id_manifest)
    if not files:
        raise ValueError(f"No {dbcan_cgc.CGC_GENES_FILENAME} found under {dbcan_dir!r}")

    rows = []
    genomes_with_clusters = 0

    for genome_id, path in sorted(files.items()):
        result = dbcan_cgc.parse(path, sample_id=genome_id, file_type="membership")
        membership = result.data

        if membership.empty:
            # A genome with no clusters contributes no rows. That is an absence
            # of members, not a zero-length member, so nothing is written for
            # it here — genome-level zero is recorded in cgc_summary_matrix
            # (AF-6).
            print(f"# NOTE: {genome_id}: no CGC members; contributes no rows.",
                  file=sys.stderr)
            continue

        genomes_with_clusters += 1
        for _, row in membership.iterrows():
            record = describe_gene(row)
            record["genome_id"] = genome_id
            record["source_tool"] = "dbcan"
            record["parser"] = result.parser
            record["parser_version"] = result.parser_version
            rows.append(record)

        clusters = membership["cgc_id"].nunique()
        sulfatases = sum(1 for r in rows[-len(membership):] if r["is_sulfatase"])
        print(f"# {genome_id}: {len(membership)} genes in {clusters} CGC(s), "
              f"{sulfatases} carrying a sulfatase annotation", file=sys.stderr)

    if not rows:
        raise ValueError(
            "No CGC member genes found in any genome. If dbCAN ran, check that "
            f"{dbcan_cgc.CGC_GENES_FILENAME} is not header-only: a CAZyme "
            "signature must be typed in cgc.gff for any cluster to form."
        )

    frame = pd.DataFrame(rows)
    for column in OUTPUT_COLUMNS:
        if column not in frame.columns:
            frame[column] = ""

    print(f"# {len(frame)} clustered genes across {genomes_with_clusters} genome(s)",
          file=sys.stderr)

    return frame[OUTPUT_COLUMNS]


def main():
    parser = argparse.ArgumentParser(
        description="Build the per-gene CGC membership table."
    )
    parser.add_argument("--dbcan-dir", required=True)
    parser.add_argument("--id-manifest", default=None)
    parser.add_argument("--output", "-o", required=True)
    args = parser.parse_args()

    manifest = load_id_manifest(args.id_manifest) if args.id_manifest else None
    frame = build(args.dbcan_dir, id_manifest=manifest)

    write_canonical(frame, args.output,
                    sort_by=["genome_id", "contig_id", "gene_start"])


if __name__ == "__main__":
    main()
