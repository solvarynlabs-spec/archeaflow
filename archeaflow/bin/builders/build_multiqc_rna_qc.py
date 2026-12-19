#!/usr/bin/env python3
"""
Build an ArcheaFlow-specific MultiQC General Statistics summary.

Inputs:
  - BARRNAP GFF3 files
  - tRNAscan-SE tabular files
  - extracted 16S FASTA files

Output:
  - MultiQC custom-content YAML with one row per sample

This module is a reporting adapter only. It reuses ArcheaFlow's
existing parser semantics and FASTA iterator instead of redefining
biological interpretation elsewhere.
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Dict, Iterator, Tuple

import yaml

# Resolve repository-local parser/builder imports when this file is
# executed directly as a standalone ArcheaFlow builder.
PROJECT_ROOT = Path(__file__).resolve().parents[2]
PARSER_DIR = PROJECT_ROOT / "bin" / "parsers"
BUILDER_DIR = PROJECT_ROOT / "bin" / "builders"

import sys

sys.path.insert(0, str(PARSER_DIR))
sys.path.insert(0, str(BUILDER_DIR))

from barrnap import parse as parse_barrnap
from trnascan import parse as parse_trnascan
from sequence_identity import iter_fasta


def barrnap_counts(path: str, sample_id: str) -> Dict[str, int]:
    """Count 5S, 16S and 23S rRNA features from BARRNAP output."""
    result = parse_barrnap(path, sample_id=sample_id)
    df = result.data

    if df.empty:
        return {
            "barrnap_5s_count": 0,
            "barrnap_16s_count": 0,
            "barrnap_23s_count": 0,
        }

    counts = df["rrna_type"].value_counts()

    return {
        "barrnap_5s_count": int(counts.get("5S_rRNA", 0)),
        "barrnap_16s_count": int(counts.get("16S_rRNA", 0)),
        "barrnap_23s_count": int(counts.get("23S_rRNA", 0)),
    }


def trnascan_stats(path: str, sample_id: str) -> Dict[str, int]:
    """Return tRNA, pseudogene and intron-bearing tRNA counts."""
    result = parse_trnascan(path, sample_id=sample_id)
    df = result.data

    if df.empty:
        return {
            "trna_count": 0,
            "trna_pseudogene_count": 0,
            "trna_intron_count": 0,
        }

    pseudo = df["note"].astype(str).str.lower().str.strip().eq("pseudo")

    intron_begin = df["intron_begin"].fillna(0)
    intron_end = df["intron_end"].fillna(0)

    has_intron = intron_begin.ne(0) | intron_end.ne(0)

    return {
        "trna_count": int((~pseudo).sum()),
        "trna_pseudogene_count": int(pseudo.sum()),
        "trna_intron_count": int((~pseudo & has_intron).sum()),
    }


def fasta_count(path: str) -> int:
    """Count FASTA records using ArcheaFlow's existing FASTA iterator."""
    return sum(1 for _record_id, _sequence in iter_fasta(path))


def sample_id_from_file(path: Path, suffix: str) -> str:
    """Recover sample ID from a sample-specific output filename."""
    name = path.name

    if not name.endswith(suffix):
        raise ValueError(
            f"Unexpected filename {name!r}; expected suffix {suffix!r}"
        )

    return name[: -len(suffix)]


def build_summary(
    barrnap_dir: str,
    trnascan_dir: str,
    fasta_16s_dir: str,
) -> Dict[str, Dict[str, int]]:
    """Build one MultiQC row per sample."""
    barrnap_root = Path(barrnap_dir)
    trnascan_root = Path(trnascan_dir)
    fasta_root = Path(fasta_16s_dir)

    samples = set()

    barrnap_files = {}
    for path in sorted(barrnap_root.glob("*.barrnap.gff")):
        sample = sample_id_from_file(path, ".barrnap.gff")
        barrnap_files[sample] = path
        samples.add(sample)

    trnascan_files = {}
    for path in sorted(trnascan_root.glob("*.trnascan.txt")):
        sample = sample_id_from_file(path, ".trnascan.txt")
        trnascan_files[sample] = path
        samples.add(sample)

    fasta_files = {}
    for path in sorted(fasta_root.glob("*.16S.fasta")):
        sample = sample_id_from_file(path, ".16S.fasta")
        fasta_files[sample] = path
        samples.add(sample)

    if not samples:
        raise ValueError("No BARRNAP, tRNAscan-SE or 16S files found.")

    output: Dict[str, Dict[str, int]] = {}

    for sample in sorted(samples):
        row: Dict[str, int] = {}

        if sample in barrnap_files:
            row.update(
                barrnap_counts(str(barrnap_files[sample]), sample)
            )

        if sample in trnascan_files:
            row.update(
                trnascan_stats(str(trnascan_files[sample]), sample)
            )

        if sample in fasta_files:
            row["extracted_16s_count"] = fasta_count(
                str(fasta_files[sample])
            )

        output[sample] = row

    return output


def build_multiqc_document(
    data: Dict[str, Dict[str, int]]
) -> Dict:
    """Create a dedicated MultiQC RNA QC table."""
    return {
        "id": "archeaflow_rna_qc",
        "section_name": "ArcheaFlow RNA QC",
        "description": (
            "Ribosomal RNA and tRNA quality-control metrics generated "
            "from BARRNAP, tRNAscan-SE and ArcheaFlow 16S extraction."
        ),
        "plot_type": "table",
        "pconfig": {
            "id": "archeaflow_rna_qc_table",
            "title": "ArcheaFlow RNA QC",
            "col1_header": "Sample",
        },
        "headers": {
            "barrnap_5s_count": {
                "title": "5S rRNA",
                "description": (
                    "Number of 5S rRNA features predicted by BARRNAP."
                ),
            },
            "barrnap_16s_count": {
                "title": "16S rRNA",
                "description": (
                    "Number of 16S rRNA features predicted by BARRNAP."
                ),
            },
            "barrnap_23s_count": {
                "title": "23S rRNA",
                "description": (
                    "Number of 23S rRNA features predicted by BARRNAP."
                ),
            },
            "trna_count": {
                "title": "tRNAs",
                "description": (
                    "Non-pseudogene tRNAs predicted by tRNAscan-SE."
                ),
            },
            "trna_pseudogene_count": {
                "title": "tRNA Pseudo",
                "description": "tRNAs flagged as pseudogenes.",
            },
            "trna_intron_count": {
                "title": "tRNA Introns",
                "description": (
                    "Non-pseudogene tRNAs with non-zero intron bounds."
                ),
            },
            "extracted_16s_count": {
                "title": "Extracted 16S",
                "description": (
                    "16S rRNA sequences successfully extracted by ArcheaFlow."
                ),
            },
        },
        "data": data,
    }

def main() -> None:
    parser = argparse.ArgumentParser(
        description="Build ArcheaFlow MultiQC RNA/tRNA summary."
    )
    parser.add_argument("--barrnap-dir", required=True)
    parser.add_argument("--trnascan-dir", required=True)
    parser.add_argument("--16s-dir", required=True)
    parser.add_argument("--output", required=True)

    args = parser.parse_args()

    data = build_summary(
        args.barrnap_dir,
        args.trnascan_dir,
        args.__dict__["16s_dir"],
    )

    document = build_multiqc_document(data)

    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)

    with output.open("w") as handle:
        yaml.safe_dump(
            document,
            handle,
            sort_keys=False,
            default_flow_style=False,
        )


if __name__ == "__main__":
    main()
