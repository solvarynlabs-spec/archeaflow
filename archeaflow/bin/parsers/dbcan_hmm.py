#!/usr/bin/env python3
"""
dbcan_hmm.py — ArcheaFlow parser for dbCAN's HMMER (pyHMMER) results.

Parses `dbCAN_hmm_results.tsv` and returns one canonical record per HMM domain
hit, preserving HMMER's own statistics and coordinates.

Parser Contract:
    sample_id
    gene_id
    cazyme_family
    raw_cazyme_hit
    hmm_length
    target_length
    ievalue
    hmm_start
    hmm_end
    domain_start
    domain_end
    coverage
    hmm_source

Why this file and not overview.tsv
----------------------------------
`overview.tsv`'s dbCAN_hmm column carries a family with coordinates glued into
one string — "AA2(66-169)" — and joins multiple domains with "+". That is a
display format, not a data format. `dbCAN_hmm_results.tsv` carries the same
information in named columns, plus the i-Evalue and HMM-side coordinates that
the summary discards.

Family naming
-------------
`HMM Name` is the HMM filename: "AA2.hmm", "GT81.hmm". The ".hmm" suffix is a
file extension, not part of the family name, and is stripped. Nothing else
about the token is altered — in particular, subfamily suffixes in either the
official CAZy form (GH5_4) or the dbCAN-sub eCAMI form (GH5_e123) are
preserved exactly, because "e123" is an eCAMI cluster and NOT CAZy subfamily
123.

This parser preserves; it does not filter. dbCAN's definition of a CAZyme
("predicted by at least 2 tools") is a scientific threshold and belongs to the
builder layer. See docs/ARCHITECTURE.md AF-3 and §2.
"""

import argparse
import re
import sys
from pathlib import Path
from typing import List, Optional

import pandas as pd

from common import ParserResult, find_column, read_table


__version__ = "1.0.0"

# The native filename dbCAN writes for its HMMER CAZy search output. AF-3:
# a builder locates a tool's output by asking the parser that owns the format.
NATIVE_FILENAME = "dbCAN_hmm_results.tsv"


HMM_NAME_ALIASES = ["hmm name", "hmm_name", "hmm"]
TARGET_NAME_ALIASES = ["target name", "target_name", "gene id", "gene_id", "query"]

# Optional columns. A missing one produces an empty field and a warning rather
# than a parse failure, because dbCAN's column set has changed between releases.
OPTIONAL_COLUMNS = {
    "hmm_length": ["hmm length", "hmm_length"],
    "target_length": ["target length", "target_length"],
    "ievalue": ["i-evalue", "ievalue", "i evalue", "e value", "evalue"],
    "hmm_start": ["hmm from", "hmm_from"],
    "hmm_end": ["hmm to", "hmm_to"],
    "domain_start": ["target from", "target_from"],
    "domain_end": ["target to", "target_to"],
    "coverage": ["coverage"],
    "hmm_source": ["hmm file name", "hmm_file_name"],
}

# Same family shape the DIAMOND parser accepts, so the two tools' output can be
# unioned on cazyme_family without normalisation on either side.
FAMILY_RE = re.compile(r"^[A-Za-z]{2,4}\d+(?:_e?\d+)?$")

HMM_SUFFIX_RE = re.compile(r"\.hmm$", re.IGNORECASE)


def hmm_name_to_family(hmm_name: str) -> str:
    """
    Convert an HMM filename into a CAZy family token.

    "AA2.hmm" -> "AA2"; "GH13_49.hmm" -> "GH13_49".

    Raises ValueError when the result is not a recognisable family token. A
    silently unrecognised HMM name would drop a real domain hit, which reads
    downstream as a missing enzyme — the false negative this parser exists to
    avoid.
    """
    if not isinstance(hmm_name, str) or not hmm_name.strip():
        raise ValueError("Empty HMM name.")

    family = HMM_SUFFIX_RE.sub("", hmm_name.strip())

    if not FAMILY_RE.match(family):
        raise ValueError(
            f"HMM name {hmm_name!r} does not yield a recognisable CAZy family "
            f"token (got {family!r}). The dbCAN HMM naming convention may have "
            f"changed; review bin/parsers/dbcan_hmm.py rather than skipping "
            f"this hit."
        )

    return family


def parse(input_path: str, sample_id: Optional[str] = None) -> ParserResult:
    """
    Parse dbCAN_hmm_results.tsv into the canonical ArcheaFlow schema.

    One record per HMM domain hit. A gene with two domains of the same family
    produces two records with distinct coordinates; they are not deduplicated,
    because two domains is a different biological statement from one.
    """
    warnings: List[str] = []
    file_path = str(input_path)

    if not Path(file_path).exists():
        raise FileNotFoundError(f"dbCAN HMM results not found: {file_path}")

    try:
        df = read_table(file_path)
    except Exception as exc:
        raise ValueError(f"Failed to read dbCAN HMM results: {exc}") from exc

    hmm_col = find_column(df, HMM_NAME_ALIASES)
    if hmm_col is None:
        raise ValueError(
            f"No HMM name column found. Looked for {HMM_NAME_ALIASES}. "
            f"Available columns: {list(df.columns)}"
        )

    target_col = find_column(df, TARGET_NAME_ALIASES)
    if target_col is None:
        raise ValueError(
            f"No target/gene column found. Looked for {TARGET_NAME_ALIASES}. "
            f"Available columns: {list(df.columns)}"
        )

    optional_cols = {}
    for name, aliases in OPTIONAL_COLUMNS.items():
        resolved = find_column(df, aliases)
        optional_cols[name] = resolved
        if resolved is None:
            warnings.append(f"No {name} column found; field will be empty.")

    records = []

    for row_number, (_, row) in enumerate(df.iterrows(), start=2):
        gene_id = str(row[target_col]).strip()
        raw_hit = str(row[hmm_col]).strip()

        if not gene_id or not raw_hit:
            continue

        try:
            family = hmm_name_to_family(raw_hit)
        except ValueError as exc:
            raise ValueError(f"{file_path} line {row_number}: {exc}") from exc

        record = {
            "sample_id": sample_id,
            "gene_id": gene_id,
            "cazyme_family": family,
            "raw_cazyme_hit": raw_hit,
        }
        for name, col in optional_cols.items():
            record[name] = "" if col is None else str(row[col]).strip()

        records.append(record)

    canonical_columns = [
        "sample_id", "gene_id", "cazyme_family", "raw_cazyme_hit",
        "hmm_length", "target_length", "ievalue",
        "hmm_start", "hmm_end", "domain_start", "domain_end",
        "coverage", "hmm_source",
    ]

    data = pd.DataFrame(records, columns=canonical_columns)

    if data.empty:
        warnings.append("No dbCAN HMM hits detected.")

    return ParserResult(
        data=data,
        sample_id=sample_id,
        source=file_path,
        parser="dbcan_hmm",
        parser_version=__version__,
        warnings=warnings,
        metadata={"tool": "dbCAN", "output_type": "hmm"},
    )


def main():
    parser = argparse.ArgumentParser(
        description="Parse dbCAN_hmm_results.tsv into the canonical ArcheaFlow CAZyme table."
    )
    parser.add_argument("--input", "-i", required=True, help="Path to dbCAN_hmm_results.tsv")
    parser.add_argument("--sample-id", "-s", default=None, help="Sample/genome identifier")
    args = parser.parse_args()

    result = parse(args.input, args.sample_id)
    result.data.to_csv(sys.stdout, sep="\t", index=False)

    for warning in result.warnings:
        print(f"# WARNING: {warning}", file=sys.stderr)


if __name__ == "__main__":
    main()
