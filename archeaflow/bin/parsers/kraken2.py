#!/usr/bin/env python3
"""
kraken2.py – ArcheaFlow parser for Kraken2 --report output.

Rewritten to ArcheaFlow Parser Contract v1.0 (see common.py). The
original parse_kraken2.py's 6-column positional mapping (percent,
clade reads, direct reads, rank code, taxid, name) was actually
correct against Kraken2's real report format — no bug there. The
significant change in this revision is scope, not indexing:

  * The original returned only the single highest species/strain-rank
    (S/S1) row and discarded the rest of the taxonomic tree. That is a
    real loss of information (Rule E) — contamination screening,
    domain-level checks, and anything below species rank all need
    rows this parser used to throw away. This version returns every
    row in the report; picking a "top hit" from it is one `.iloc[0]`
    away for whoever wants that and belongs at the engine/builder
    layer, not baked into the parser.
  * `name` retains Kraken2's leading-whitespace indentation removed
    (cosmetic only — the indentation encodes tree depth redundantly
    with `rank_code`, so stripping it loses no information) but the
    exact rank_code and taxid are preserved verbatim.

Kraken2 report columns (no header line in the native output), 0-indexed:
    0 percent_covered   (% of reads covered by the clade rooted here)
    1 reads_clade       (# reads covered by the clade, cumulative)
    2 reads_direct      (# reads assigned directly to this taxon)
    3 rank_code         (U, R, D, K, P, C, O, F, G, S, S1, ...)
    4 taxid             (NCBI taxonomy ID)
    5 name              (scientific name, indented by depth in source)

Usage:
    python kraken2.py --input sample.kraken2.report.txt --sample-id my_sample
"""

import argparse
import sys
from pathlib import Path
from typing import List, Optional

import pandas as pd
from common import ParserResult

__version__ = "1.0.0"

COLUMN_NAMES = [
    "percent_covered", "reads_clade", "reads_direct", "rank_code", "taxid", "name",
]
NUMERIC_COLUMNS = ["percent_covered", "reads_clade", "reads_direct", "taxid"]
EXPECTED_FIELDS = 6


def parse(input_path: str, sample_id: Optional[str] = None) -> ParserResult:
    """
    Parse a Kraken2 --report output file.

    Parameters
    ----------
    input_path : str
        Path to the Kraken2 report (tab-separated, no header).
    sample_id : str, optional
        Identifier for the sample; attached to every row.

    Returns
    -------
    ParserResult
        .data has one row per taxon in the report (the full tree, not
        just the top hit): sample_id, percent_covered, reads_clade,
        reads_direct, rank_code, taxid, name.
    """
    warnings: List[str] = []
    file_path = str(input_path)

    if not Path(file_path).exists():
        raise FileNotFoundError(f"Kraken2 report not found: {file_path}")

    records = []
    with open(file_path) as fh:
        for line_no, line in enumerate(fh, start=1):
            if not line.strip():
                continue
            fields = line.rstrip("\n").split("\t")
            if len(fields) != EXPECTED_FIELDS:
                warnings.append(
                    f"Line {line_no}: expected {EXPECTED_FIELDS} tab-separated fields, "
                    f"got {len(fields)} — skipped."
                )
                continue
            row = dict(zip(COLUMN_NAMES, fields))
            row["name"] = row["name"].strip()
            if sample_id is not None:
                row = {"sample_id": sample_id, **row}
            records.append(row)

    cols = (["sample_id"] if sample_id is not None else []) + COLUMN_NAMES
    data = pd.DataFrame(records, columns=cols)

    for col in NUMERIC_COLUMNS:
        if col in data.columns:
            data[col] = pd.to_numeric(data[col], errors="coerce")

    if data.empty:
        warnings.append("Kraken2 report contained no usable rows.")

    return ParserResult(
        data=data,
        sample_id=sample_id,
        source=file_path,
        parser="kraken2",
        parser_version=__version__,
        warnings=warnings,
        metadata={"tool": "Kraken2", "output_type": "report"},
    )


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def main():
    parser = argparse.ArgumentParser(
        description="Parse a Kraken2 --report file into canonical format."
    )
    parser.add_argument("--input", "-i", required=True, help="Path to Kraken2 report")
    parser.add_argument("--sample-id", "-s", default=None, help="Sample identifier")
    args = parser.parse_args()

    result = parse(args.input, args.sample_id)
    result.data.to_csv(sys.stdout, sep="\t", index=False)
    if result.warnings:
        for w in result.warnings:
            print(f"# WARNING: {w}", file=sys.stderr)


if __name__ == "__main__":
    main()
