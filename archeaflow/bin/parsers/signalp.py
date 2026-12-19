#!/usr/bin/env python3
"""
signalp.py – ArcheaFlow parser for SignalP 6.0 prediction_results.txt.

Rewritten to ArcheaFlow Parser Contract v1.0 (see common.py).

IMPORTANT — format correction, not yet validated against a real run:
The original parse_signalp.py read a GFF3 file and counted
"Signal_peptide" features. SignalP 6.0's actual primary, richest output
is `prediction_results.txt` — a tab-separated, one-row-per-protein
summary with the predicted signal peptide class, a probability for
each of the six possible classes (OTHER, SP(Sec/SPI), LIPO(Sec/SPII),
TAT(Tat/SPI), TATLIPO(Tat/SPII), PILIN(Sec/SPIII)), and the predicted
cleavage site. `output.gff3` is a secondary file with just
coordinates — using it as the primary source (as the original did)
throws away the prediction class and every probability. This version
parses prediction_results.txt instead.

The SignalP module itself isn't wired into ArcheaFlow yet (SignalP 6.0
is DTU Health Tech-licensed with no bioconda/biocontainer distribution
— see modules/local/README.md), so this parser has NOT been run
against real SignalP 6 output, only checked against the documented
column layout (DTU Health Tech bioinformatics guidance page). Column
names are read from the file's own header rather than hardcoded
positions specifically because of that uncertainty — the exact class
columns are known to vary by the --organism flag (e.g. a
prokaryote-mode run may not emit a PILIN column), and a header-driven
parser tracks whatever this run actually produced instead of assuming.
Treat as provisional until it's been run against a real
prediction_results.txt and this note can be removed.

Usage:
    python signalp.py --input prediction_results.txt --sample-id my_sample
"""

import argparse
import sys
from pathlib import Path
from typing import List, Optional

import pandas as pd
from common import ParserResult, to_snake_case

__version__ = "1.0.0"

REQUIRED_COLUMNS = ["id", "prediction"]


def parse(input_path: str, sample_id: Optional[str] = None) -> ParserResult:
    """
    Parse a SignalP 6.0 prediction_results.txt file.

    Parameters
    ----------
    input_path : str
        Path to prediction_results.txt.
    sample_id : str, optional
        Identifier for the sample; attached to every row.

    Returns
    -------
    ParserResult
        .data has one row per protein: id, prediction (predicted SP
        class), a probability column per class this run reported, and
        cs_position (cleavage site + probability, kept as SignalP's
        own free-text string rather than split into separate fields).
    """
    warnings: List[str] = []
    file_path = str(input_path)

    if not Path(file_path).exists():
        raise FileNotFoundError(f"SignalP prediction_results.txt not found: {file_path}")

    with open(file_path) as fh:
        raw_lines = [line.rstrip("\n") for line in fh]

    header_fields: Optional[List[str]] = None
    data_lines: List[str] = []
    for line in raw_lines:
        if not line.strip():
            continue
        content = line.lstrip("#").strip()
        if header_fields is None and content.startswith("ID") and "Prediction" in content:
            header_fields = content.split("\t")
            continue
        if line.startswith("#"):
            continue  # run-info comment line
        data_lines.append(line)

    if header_fields is None:
        raise ValueError(
            f"No SignalP header line (containing 'ID' and 'Prediction') found in {file_path}"
        )

    canonical_names = [to_snake_case(h) for h in header_fields]
    n_cols = len(canonical_names)

    records = []
    for line_no, line in enumerate(data_lines, start=1):
        fields = line.split("\t")
        if len(fields) != n_cols:
            warnings.append(
                f"Data line {line_no}: expected {n_cols} fields (from header), "
                f"got {len(fields)} — skipped."
            )
            continue
        records.append(dict(zip(canonical_names, fields)))

    data = pd.DataFrame(records, columns=canonical_names)

    missing_required = [c for c in REQUIRED_COLUMNS if c not in data.columns]
    if missing_required:
        raise ValueError(
            f"SignalP header is missing expected column(s): {missing_required}. "
            f"Header found: {header_fields}"
        )

    # Probability columns are numeric; id/prediction/cs_position stay text.
    for col in canonical_names:
        if col not in ("id", "prediction", "cs_position"):
            data[col] = pd.to_numeric(data[col], errors="coerce")

    if sample_id is not None:
        data.insert(0, "sample_id", sample_id)

    if data.empty:
        warnings.append("No predictions found in SignalP output.")

    return ParserResult(
        data=data,
        sample_id=sample_id,
        source=file_path,
        parser="signalp",
        parser_version=__version__,
        warnings=warnings,
        metadata={"tool": "SignalP", "output_type": "prediction_results"},
    )


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def main():
    parser = argparse.ArgumentParser(
        description="Parse a SignalP 6.0 prediction_results.txt file into canonical format."
    )
    parser.add_argument("--input", "-i", required=True, help="Path to prediction_results.txt")
    parser.add_argument("--sample-id", "-s", default=None, help="Sample identifier")
    args = parser.parse_args()

    result = parse(args.input, args.sample_id)
    result.data.to_csv(sys.stdout, sep="\t", index=False)
    if result.warnings:
        for w in result.warnings:
            print(f"# WARNING: {w}", file=sys.stderr)


if __name__ == "__main__":
    main()
