#!/usr/bin/env python3
"""
build_protein_table.py — builds the canonical PROTEIN table.

Schema: docs/DATA_CONTRACTS.md "PROTEIN".

Source: Prodigal's .faa (protein FASTA). Prodigal writes FASTA headers
in the form `>1_1 # 337 # 2799 # 1 # ID=1_1;partial=00;...` — the
leading token before the first space is the same ID used in the GFF
(bin/parsers/prodigal.py), so protein_id == gene_id here by
construction, not by assumption (see docs/DATA_CONTRACTS.md's
"PROTEIN" note on why they're still kept as two columns).

`sequence` and `sequence_sha256` are populated here (B2). They are the
Core's half of the identity contract the downstream structural layer
verifies against — it recomputes the hash from the FASTA it receives and
compares. Canonicalisation and hashing live in sequence_identity.py, not
inline here, so exactly one implementation of the rule exists.

An unparseable sequence FAILS THE BUILD. A protein with an internal stop
codon or an illegal residue is a translation error; emitting it with a
hash would give a wrong protein a canonical identity and propagate it
downstream as if verified.

`molecular_weight`, `theoretical_pi`, `gravy`, and
`amino_acid_composition` are deliberately NOT computed — see
docs/DATA_CONTRACTS.md "Known gaps": these are Python-analysis-layer
work, downstream of the canonical layer, not builder work.

No biopython dependency — this is a FASTA read and a hash.

Usage:
    python build_protein_table.py --faa-dir path/to/staged/prodigal --output protein_table.tsv

Directory layout: flat *.faa files, one per sample, named
`<sample_id>.faa` (matches modules/local/prodigal/main.nf's
`${prefix}.faa` output).
"""

import argparse
import sys
from typing import Dict, List, Optional, Tuple

import pandas as pd
from builder_common import iter_sample_files, load_id_manifest, source_file_label, write_canonical
from sequence_identity import (
    CANONICALISATION_VERSION,
    InvalidSequenceError,
    canonicalize_sequence,
    iter_fasta,
    sequence_sha256,
)

OUTPUT_COLUMNS = [
    "genome_id", "sample_id", "protein_id", "gene_id",
    "sequence", "sequence_sha256", "sequence_length",
    "canonicalisation_version",
    "source_tool", "source_file",
]


def _read_faa(path: str) -> List[Tuple[str, str, str, int]]:
    """Return [(protein_id, canonical_sequence, sha256, length), ...].

    Raises InvalidSequenceError (via sequence_identity) rather than
    skipping or repairing a protein whose translation is invalid.
    """
    records = []
    for record_id, raw in iter_fasta(path):
        canonical = canonicalize_sequence(raw, protein_id=record_id)
        records.append(
            (record_id, canonical, sequence_sha256(canonical, protein_id=record_id),
             len(canonical))
        )
    return records


def build(faa_dir: str,
          id_manifest: Optional[Dict[str, str]] = None) -> pd.DataFrame:
    files = iter_sample_files(faa_dir, "*.faa", strip_suffixes=[".faa"], id_manifest=id_manifest)
    if not files:
        raise ValueError(f"No *.faa files found under {faa_dir!r}")

    rows = []
    for sample_id, path in files.items():
        try:
            records = _read_faa(path)
        except InvalidSequenceError as exc:
            # Fail loudly, naming the genome — a bad translation must not
            # reach the canonical layer wearing a valid-looking hash.
            raise InvalidSequenceError(f"[{sample_id}] {exc}") from exc
        for protein_id, sequence, sha256, seq_len in records:
            rows.append({
                "genome_id": sample_id,
                "sample_id": sample_id,
                "protein_id": protein_id,
                "gene_id": protein_id,  # 1:1 by construction — see module docstring
                "sequence": sequence,
                "sequence_sha256": sha256,
                "sequence_length": seq_len,
                "canonicalisation_version": CANONICALISATION_VERSION,
                "source_tool": "Prodigal",
                "source_file": source_file_label(path, id_manifest=id_manifest),
            })

    if not rows:
        raise ValueError("All .faa files were empty — nothing to build.")

    df = pd.DataFrame(rows)
    return df[OUTPUT_COLUMNS]


def main():
    ap = argparse.ArgumentParser(description="Build the canonical PROTEIN table.")
    ap.add_argument("--faa-dir", required=True)
    ap.add_argument("--id-manifest", default=None,
                    help="TSV of genome_id<TAB>staged_filename, written by the "
                         "Nextflow layer from each channel's meta map. When given, "
                         "genome identity comes from meta, never from a filename.")
    ap.add_argument("--output", "-o", default=None)
    args = ap.parse_args()

    df = build(args.faa_dir,

                   id_manifest=(load_id_manifest(args.id_manifest) if args.id_manifest else None))

    if args.output:
        write_canonical(df, args.output, sort_by=["sample_id", "protein_id"])
    else:
        df.sort_values(["sample_id", "protein_id"]).to_csv(sys.stdout, sep="\t", index=False)


if __name__ == "__main__":
    main()
