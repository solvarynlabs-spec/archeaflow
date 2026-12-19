#!/usr/bin/env python3
"""
dbcan_sub.py — ArcheaFlow parser for dbCAN-sub HMM results.

Parses `dbCANsub_hmm_results.tsv`: one record per subfamily domain hit, with
the substrate dbCAN assigns to that subfamily and the domain's coordinates on
the query protein.

Parser Contract:
    sample_id
    gene_id
    cazyme_family
    raw_cazyme_hit
    substrate
    domain_start
    domain_end
    coverage
    ievalue

`Subfam Name` carries the same token shape as the other dbCAN outputs
("GT2", "AA2_e1", "GT81_e16") with no .hmm suffix, so it needs no
normalisation. The "e" prefix marks an eCAMI cluster and is preserved: e16 is
not CAZy subfamily 16.

dbCAN writes "-" for a subfamily with no substrate mapping, and separates
multiple substrate labels with ";". Both are its own conventions and are
handled here rather than downstream.
"""

import argparse
import re
import sys
from pathlib import Path
from typing import List, Optional

import pandas as pd

from common import ParserResult, find_column, read_table


__version__ = "1.0.0"

# The native filename dbCAN writes for its dbCAN-sub eCAMI CAZy search output.
# AF-3: a builder locates a tool's output by asking the parser that owns the
# format.
NATIVE_FILENAME = "dbCANsub_hmm_results.tsv"

SUBFAM_ALIASES = ["subfam name", "subfam_name", "subfamily"]
TARGET_ALIASES = ["target name", "target_name", "gene id", "gene_id"]

OPTIONAL_COLUMNS = {
    "substrate": ["substrate"],
    "domain_start": ["target from", "target_from"],
    "domain_end": ["target to", "target_to"],
    "coverage": ["coverage"],
    "ievalue": ["i-evalue", "ievalue", "i evalue"],
}

FAMILY_RE = re.compile(r"^[A-Za-z]{2,4}\d+(?:_e?\d+)?$")

PLACEHOLDER = {"", "-", "na", "n/a", "nan", "none", "null"}


def clean_substrate(raw: str) -> str:
    """Normalise dbCAN's substrate field; "-" and empties become an empty string."""
    if not isinstance(raw, str):
        return ""
    raw = raw.strip()
    if raw.casefold() in PLACEHOLDER:
        return ""
    parts = sorted({
        p.strip() for p in raw.split(";")
        if p.strip() and p.strip().casefold() not in PLACEHOLDER
    })
    return ";".join(parts)


def parse(input_path: str, sample_id: Optional[str] = None) -> ParserResult:
    warnings: List[str] = []
    file_path = str(input_path)

    if not Path(file_path).exists():
        raise FileNotFoundError(f"dbCAN-sub results not found: {file_path}")

    df = read_table(file_path)

    subfam_col = find_column(df, SUBFAM_ALIASES)
    if subfam_col is None:
        raise ValueError(
            f"No subfamily column found. Looked for {SUBFAM_ALIASES}. "
            f"Available columns: {list(df.columns)}"
        )

    target_col = find_column(df, TARGET_ALIASES)
    if target_col is None:
        raise ValueError(
            f"No target/gene column found. Looked for {TARGET_ALIASES}. "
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
        raw_hit = str(row[subfam_col]).strip()

        if not gene_id or not raw_hit:
            continue

        if not FAMILY_RE.match(raw_hit):
            raise ValueError(
                f"{file_path} line {row_number}: subfamily token {raw_hit!r} does "
                f"not match the expected CAZy family shape. The dbCAN-sub naming "
                f"convention may have changed; review bin/parsers/dbcan_sub.py "
                f"rather than skipping this hit."
            )

        record = {
            "sample_id": sample_id,
            "gene_id": gene_id,
            "cazyme_family": raw_hit,
            "raw_cazyme_hit": raw_hit,
        }
        for name, col in optional_cols.items():
            value = "" if col is None else str(row[col]).strip()
            record[name] = clean_substrate(value) if name == "substrate" else value
        records.append(record)

    canonical_columns = [
        "sample_id", "gene_id", "cazyme_family", "raw_cazyme_hit",
        "substrate", "domain_start", "domain_end", "coverage", "ievalue",
    ]
    data = pd.DataFrame(records, columns=canonical_columns)

    if data.empty:
        warnings.append("No dbCAN-sub hits detected.")

    return ParserResult(
        data=data, sample_id=sample_id, source=file_path,
        parser="dbcan_sub", parser_version=__version__,
        warnings=warnings, metadata={"tool": "dbCAN", "output_type": "dbcan_sub"},
    )


def main():
    ap = argparse.ArgumentParser(description="Parse dbCANsub_hmm_results.tsv.")
    ap.add_argument("--input", "-i", required=True)
    ap.add_argument("--sample-id", "-s", default=None)
    args = ap.parse_args()
    result = parse(args.input, args.sample_id)
    result.data.to_csv(sys.stdout, sep="\t", index=False)
    for w in result.warnings:
        print(f"# WARNING: {w}", file=sys.stderr)


if __name__ == "__main__":
    main()
