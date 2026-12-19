#!/usr/bin/env python3
"""
build_candidate_manifest.py — the ArcheaFlow Core -> TIA handoff artifact.

Joins the canonical PROTEIN and CAZYME tables into one machine-readable
manifest of enzyme candidates, and nothing more. This is the boundary
object: everything upstream of it is Core's responsibility, everything
downstream is TIA's.

WHAT THIS DELIBERATELY DOES NOT DO
----------------------------------
No descriptor is computed here. No mechanism is inferred, no stability or
halophilicity is scored, no candidate is ranked. Those are TIA's job, and
computing them in Core would put biological interpretation inside the
annotation pipeline -- the exact architectural boundary this project
maintains.

Selection is recorded, not invented: a candidate is included because it
carries a CAZyme annotation, and `selection_reason` says so. If a future
selection policy is added it must be stated in the manifest too, so a
reader can always tell why a given protein is in the file.

IDENTITY
--------
Every field comes from the canonical tables, which take identity from the
workflow's metadata. Nothing here derives identity from a filename, a
staged path or a task directory. `sequence_sha256` is carried through
unchanged and is NOT recomputed: Core already computed it when it built the
protein table, and TIA recomputes it independently on receipt. Recomputing
it here would add a third opinion without adding a check.
"""

import argparse
import csv
import json
import os
import sys
from typing import Any, Dict, List

__version__ = "1.0.0"

#: Manifest schema version. Bump when the record shape changes; TIA reads
#: this to know what it is being handed.
MANIFEST_VERSION = "1.0"

REQUIRED_PROTEIN_COLUMNS = (
    "genome_id", "gene_id", "protein_id",
    "sequence", "sequence_sha256", "canonicalisation_version",
)


def read_tsv(path: str) -> List[Dict[str, str]]:
    with open(path, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh, delimiter="\t"))


def build(protein_path: str, cazyme_path: str,
          archeaflow_version: str, run_id: str) -> Dict[str, Any]:
    proteins = read_tsv(protein_path)
    if not proteins:
        raise SystemExit(
            f"{protein_path} contains no rows. Refusing to emit an empty "
            f"candidate manifest: if the annotation stage produced nothing, "
            f"that is what needs investigating, not a zero-candidate handoff "
            f"reported as success."
        )

    missing = [c for c in REQUIRED_PROTEIN_COLUMNS if c not in proteins[0]]
    if missing:
        raise SystemExit(
            f"{protein_path} is missing required column(s) {missing}. TIA "
            f"cannot verify sequence integrity without the sequence, its "
            f"declared digest, and the canonicalisation version that produced "
            f"the digest."
        )

    # Index CAZyme rows by the compound key. protein_id alone is NOT unique:
    # Prodigal's ids restart at 1 in every genome, so (genome_id, gene_id) is
    # what identifies a protein across a multi-genome run.
    cazyme_by_gene: Dict[tuple, List[Dict[str, str]]] = {}
    for row in read_tsv(cazyme_path):
        key = (row.get("genome_id", ""), row.get("gene_id", ""))
        cazyme_by_gene.setdefault(key, []).append(row)

    candidates: List[Dict[str, Any]] = []
    skipped_no_cazyme = 0

    for row in proteins:
        key = (row["genome_id"], row["gene_id"])
        hits = cazyme_by_gene.get(key, [])
        if not hits:
            # Not a candidate: TIA operates on CAZyme-annotated proteins.
            # Counted and reported rather than silently dropped.
            skipped_no_cazyme += 1
            continue

        primary = hits[0]
        candidates.append({
            "genome_id": row["genome_id"],
            "gene_id": row["gene_id"],
            "protein_id": row["protein_id"],
            "sequence": row["sequence"],
            "sequence_sha256": row["sequence_sha256"],
            "canonicalisation_version": row["canonicalisation_version"],
            "sequence_length": int(row["sequence_length"]) if row.get("sequence_length") else None,
            "cazyme_family": primary.get("cazyme_family") or None,
            "cazyme_class": primary.get("cazy_class") or primary.get("cazyme_class") or None,
            "cazyme_subfamily": primary.get("subfamily") or primary.get("cazyme_subfamily") or None,
            "selection": {
                "reason": "cazyme_annotated",
                "cazyme_hit_count": len(hits),
                # Several hits per protein are reported, not resolved.
                # Choosing a primary annotation is evidence-integration work
                # and belongs downstream; Core states what it found.
                "all_cazyme_families": sorted(
                    {h.get("cazyme_family") for h in hits if h.get("cazyme_family")}
                ),
                "source_tool": primary.get("source_tool") or None,
            },
        })

    return {
        "manifest_version": MANIFEST_VERSION,
        "producer": {
            "pipeline": "archeaflow",
            "archeaflow_version": archeaflow_version,
            "archeaflow_run_id": run_id,
            "builder": os.path.basename(__file__),
            "builder_version": __version__,
        },
        "summary": {
            "n_proteins": len(proteins),
            "n_candidates": len(candidates),
            "n_proteins_without_cazyme_annotation": skipped_no_cazyme,
        },
        "candidates": candidates,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--protein-table", required=True)
    ap.add_argument("--cazyme-table", required=True)
    ap.add_argument("--archeaflow-version", default="unknown")
    ap.add_argument("--run-id", default="unknown")
    ap.add_argument("-o", "--output", default="candidate_manifest.json")
    args = ap.parse_args()

    manifest = build(args.protein_table, args.cazyme_table,
                     args.archeaflow_version, args.run_id)

    with open(args.output, "w", encoding="utf-8") as fh:
        # sort_keys so identical input yields a byte-identical manifest.
        json.dump(manifest, fh, indent=2, sort_keys=True)
        fh.write("\n")

    summary = manifest["summary"]
    print(f"[candidate-manifest] {summary['n_candidates']} candidates from "
          f"{summary['n_proteins']} proteins "
          f"({summary['n_proteins_without_cazyme_annotation']} had no CAZyme "
          f"annotation)")

    if summary["n_candidates"] == 0:
        print("[candidate-manifest] ERROR: no candidate carried a CAZyme "
              "annotation. Emitting an empty handoff would report success for "
              "a run that found nothing to hand over.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
