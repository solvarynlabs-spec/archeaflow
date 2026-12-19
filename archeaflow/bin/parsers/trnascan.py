#!/usr/bin/env python3
"""
trnascan.py – ArcheaFlow parser for tRNAscan-SE tabular output.

Rewritten to ArcheaFlow Parser Contract v1.0 (see common.py). Notable
correction versus the original parse_trnascan.py:

  * The original discarded every field except isotype and returned
    only per-isotype counts — coordinates, anticodon, intron bounds,
    Cove/Infernal score, and (v2.0+) the pseudogene/Note column were
    all silently dropped. This version returns the full per-tRNA
    record; isotype counts are a one-line groupby away for anyone who
    wants them, and belong at the engine/builder layer, not here
    (Rules E, H).
  * tRNAscan-SE's tabular output has two header lines followed by a
    dashed separator line before data starts. The original only
    skipped lines starting with "Sequence" or "Name" and relied on
    the separator line accidentally failing a `len(cols) >= 5` check
    to skip itself. This version explicitly locates the separator line
    and starts reading data after it, which also tolerates a rerun
    with the header text repeated (multi-genome batch output).
  * `sample_id` is now a real parameter — the original derived it once
    per file from the filename, which is fine for a single-genome run
    but doesn't distinguish sequences when passed a batch output file.

Column layout (tRNAscan-SE 1.x / 2.x tabular format), 0-indexed:
    0 Name (sequence/contig id)   5 Anticodon
    1 tRNA #                      6 Intron Begin
    2 Begin                       7 Intron End
    3 End                         8 Score (Cove or Infernal)
    4 Type (isotype)              9 Note (2.0+ only — pseudogene flags etc.)

Usage:
    python trnascan.py --input genome.trnascan.txt --sample-id my_sample
"""

import argparse
import sys
from pathlib import Path
from typing import List, Optional

import pandas as pd
from common import ParserResult

__version__ = "1.0.0"

COLUMN_NAMES = [
    "seq_id", "trna_num", "begin", "end", "isotype", "anticodon",
    "intron_begin", "intron_end", "score", "note",
]
NUMERIC_COLUMNS = ["begin", "end", "intron_begin", "intron_end", "score"]
REQUIRED_MIN_FIELDS = 9  # note (10th) is 2.0+-only, optional


def parse(input_path: str, sample_id: Optional[str] = None) -> ParserResult:
    """
    Parse a tRNAscan-SE tabular output file.

    Parameters
    ----------
    input_path : str
        Path to the tRNAscan-SE tabular output.
    sample_id : str, optional
        Identifier for the sample; attached to every row.

    Returns
    -------
    ParserResult
        .data columns: sample_id, seq_id, trna_num, begin, end,
        isotype, anticodon, intron_begin, intron_end, score, note.
        One row per predicted tRNA.
    """
    warnings: List[str] = []
    file_path = str(input_path)

    if not Path(file_path).exists():
        raise FileNotFoundError(f"tRNAscan-SE output not found: {file_path}")

    with open(file_path) as fh:
        lines = [line.rstrip("\n") for line in fh if line.strip()]

    # Data starts after the dashed separator line that follows the two
    # header rows. If no separator is found (unexpected format), fall
    # back to skipping the two conventional header lines by prefix.
    data_start = None
    for i, line in enumerate(lines):
        stripped = line.strip()
        # Accept either a single contiguous dash run or several dash
        # groups separated by whitespace (both renderings show up in
        # the wild depending on how the tabular output was piped/viewed).
        if stripped and "-" in stripped and all(c in "-\t " for c in line):
            data_start = i + 1
            break
    if data_start is None:
        warnings.append(
            "No dashed header separator found; falling back to skipping lines "
            "that start with 'Sequence' or 'Name'."
        )
        data_lines = [
            l for l in lines
            if not l.startswith("Sequence") and not l.startswith("Name")
        ]
    else:
        data_lines = lines[data_start:]

    records = []
    for line in data_lines:
        fields = [f.strip() for f in line.split("\t")] if "\t" in line else line.split()
        if len(fields) < REQUIRED_MIN_FIELDS:
            continue
        row = dict(zip(COLUMN_NAMES, fields))
        row.setdefault("note", "")
        if sample_id is not None:
            row = {"sample_id": sample_id, **row}
        records.append(row)

    cols = (["sample_id"] if sample_id is not None else []) + COLUMN_NAMES
    data = pd.DataFrame(records, columns=cols)

    for col in NUMERIC_COLUMNS:
        if col in data.columns:
            data[col] = pd.to_numeric(data[col], errors="coerce")

    if data.empty:
        warnings.append("No tRNAs found in tRNAscan-SE output.")

    pseudo_count = int((data["isotype"].astype(str).str.lower() == "pseudo").sum()) if not data.empty else 0
    if pseudo_count:
        warnings.append(
            f"{pseudo_count} entries flagged 'Pseudo' in the isotype column "
            "(kept — filtering pseudogenes is a downstream decision)."
        )

    return ParserResult(
        data=data,
        sample_id=sample_id,
        source=file_path,
        parser="trnascan",
        parser_version=__version__,
        warnings=warnings,
        metadata={"tool": "tRNAscan-SE", "output_type": "tabular"},
    )


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def main():
    parser = argparse.ArgumentParser(
        description="Parse tRNAscan-SE tabular output into canonical format."
    )
    parser.add_argument("--input", "-i", required=True, help="Path to tRNAscan-SE output")
    parser.add_argument("--sample-id", "-s", default=None, help="Sample identifier")
    args = parser.parse_args()

    result = parse(args.input, args.sample_id)
    result.data.to_csv(sys.stdout, sep="\t", index=False)
    if result.warnings:
        for w in result.warnings:
            print(f"# WARNING: {w}", file=sys.stderr)


if __name__ == "__main__":
    main()
