#!/usr/bin/env python3
"""
Build the canonical genome x substrate count matrix from dbCAN-sub results.

Source:
    <genome_dir>/dbCANsub_hmm_results.tsv

Definition:
    Rows    = genomes
    Columns = substrate categories reported by dbCAN-sub
    Values  = number of unique target proteins assigned to each substrate

Rules:
    - Ignore empty / "-" substrate values.
    - Split semicolon-delimited substrate labels into individual categories.
    - Deduplicate repeated rows by (genome_id, Target Name, substrate).
    - Preserve all genomes, including genomes with zero substrate assignments.
    - When an id manifest is supplied, genome identity comes from the manifest.
"""

import argparse
import sys
from pathlib import Path
from typing import Dict, Optional, List, Tuple, Set

import pandas as pd

from builder_common import load_id_manifest, write_canonical


REQUIRED_COLUMNS = {"Target Name", "Substrate"}


def resolve_genome_id(
    genome_dir: Path,
    id_manifest: Optional[Dict[str, str]],
) -> str:
    """
    Resolve the biological genome identity for a staged dbCAN result directory.

    The canonical stage may provide an id manifest containing multiple staged
    filenames for the same genome (e.g. sample1.prodigal.faa,
    sample1.prodigal.gff, sample1.barrnap.gff). Therefore a basename match
    against manifest values is not sufficient to establish uniqueness.

    Resolution order:
      1. Exact genome_id == dbCAN directory basename.
      2. Unique exact match against a manifest staged filename.
      3. Otherwise fail loudly.
    """
    staged_name = genome_dir.name

    if id_manifest is None:
        return staged_name

    # The manifest maps staged_filename -> genome_id (load_id_manifest). The
    # dbCAN result directory is staged under its own name, so the lookup is a
    # direct dict hit. load_id_manifest already rejects a staged filename that
    # maps to two genome_ids, so a hit here is unambiguous by construction.
    if staged_name in id_manifest:
        return id_manifest[staged_name]

    # Fallback: a manifest may instead key genomes by biological id and list
    # the dbCAN directory as the staged value (genome_id -> staged_name).
    exact_staged = [
        genome_id
        for genome_id, staged in id_manifest.items()
        if str(staged) == staged_name
    ]

    if len(exact_staged) == 1:
        return exact_staged[0]

    if len(exact_staged) > 1:
        raise ValueError(
            f"Multiple genome IDs map to staged dbCAN directory "
            f"'{staged_name}': {exact_staged}"
        )

    raise ValueError(
        f"Cannot resolve genome identity for staged dbCAN directory "
        f"'{staged_name}' from the id manifest."
    )


def read_substrate_assignments(
    dbcan_dir: str,
    id_manifest: Optional[Dict[str, str]] = None,
) -> Tuple[List[str], Set[Tuple[str, str, str]]]:
    """
    Return:
        genome_ids
        unique (genome_id, target_name, substrate) assignments
    """
    root = Path(dbcan_dir)

    if not root.exists():
        raise FileNotFoundError(f"dbCAN directory does not exist: {root}")

    genome_dirs = sorted(
        p for p in root.iterdir()
        if p.is_dir()
    )

    if not genome_dirs:
        raise ValueError(f"No genome directories found under {root}")

    genome_ids: List[str] = []
    assignments: Set[Tuple[str, str, str]] = set()

    for genome_dir in genome_dirs:
        genome_id = resolve_genome_id(genome_dir, id_manifest)
        genome_ids.append(genome_id)

        result = genome_dir / "dbCANsub_hmm_results.tsv"

        if not result.exists():
            # A missing substrate result for a genome is not converted into
            # fake assignments. Keep the genome in the matrix with zeros.
            print(
                f"# NOTE: {genome_id}: no dbCANsub_hmm_results.tsv; "
                "substrate row will be zero-filled.",
                file=sys.stderr,
            )
            continue

        df = pd.read_csv(
            result,
            sep="\t",
            dtype=str,
            keep_default_na=False,
        )

        missing = REQUIRED_COLUMNS - set(df.columns)
        if missing:
            raise ValueError(
                f"{result}: missing required columns: "
                f"{', '.join(sorted(missing))}"
            )

        for _, row in df.iterrows():
            target = str(row["Target Name"]).strip()
            raw_substrate = str(row["Substrate"]).strip()

            if not target:
                continue

            if not raw_substrate or raw_substrate == "-":
                continue

            # dbCAN uses semicolon-separated substrate labels.
            substrates = {
                part.strip()
                for part in raw_substrate.split(";")
                if part.strip() and part.strip() != "-"
            }

            for substrate in substrates:
                assignments.add(
                    (genome_id, target, substrate)
                )

    return sorted(set(genome_ids)), assignments


def build(
    dbcan_dir: str,
    id_manifest: Optional[Dict[str, str]] = None,
) -> pd.DataFrame:
    genome_ids, assignments = read_substrate_assignments(
        dbcan_dir,
        id_manifest=id_manifest,
    )

    if not assignments:
        # Preserve all genome rows even when no substrate assignment exists.
        return pd.DataFrame({"genome_id": genome_ids})

    rows = sorted(assignments)

    assignment_df = pd.DataFrame(
        rows,
        columns=["genome_id", "target_name", "substrate"],
    )

    # Every row is already unique at (genome, target, substrate), so counting
    # rows gives the number of unique proteins assigned to each substrate.
    matrix = (
        assignment_df
        .groupby(["genome_id", "substrate"])
        .size()
        .unstack(fill_value=0)
    )

    matrix = matrix.reindex(
        index=genome_ids,
        fill_value=0,
    )

    matrix.index.name = "genome_id"

    return matrix.reset_index()


def main() -> None:
    ap = argparse.ArgumentParser(
        description="Build genome x substrate matrix from dbCAN-sub results."
    )
    ap.add_argument(
        "--dbcan-dir",
        required=True,
        help="Directory containing per-genome dbCAN result directories.",
    )
    ap.add_argument(
        "--id-manifest",
        default=None,
        help="TSV of genome_id<TAB>staged_filename.",
    )
    ap.add_argument(
        "--output",
        "-o",
        default=None,
    )

    args = ap.parse_args()

    manifest = (
        load_id_manifest(args.id_manifest)
        if args.id_manifest
        else None
    )

    df = build(
        args.dbcan_dir,
        id_manifest=manifest,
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
