#!/usr/bin/env python3
"""
interproscan.py – ArcheaFlow parser for InterProScan raw TSV output.

Rewritten to ArcheaFlow Parser Contract v1.0 (see common.py). Raw
InterProScan TSV output has no header row by specification — the field
order is fixed and documented (interproscan-docs.readthedocs.io,
OutputFormats), so positional parsing here isn't a Rule B violation the
way it would be for a tool that *does* write column names (contrast
with the eggNOG-mapper parser in this same directory, which reads a
real header). The position list is a named constant, not a bare index,
per the contract's stated exception.

InterProScan TSV columns, 0-indexed — 11 mandatory, up to 4 optional
depending on which flags the run used (-iprlookup, --goterms,
--pathways). A '-' means "not applicable / no match" and is InterPro's
own placeholder, kept as-is rather than converted to empty/NaN:
    0  protein_accession
    1  md5
    2  seq_length
    3  analysis              (member database, e.g. Pfam / PRINTS / Gene3D)
    4  signature_accession
    5  signature_description
    6  start
    7  end
    8  score                 (e-value or member-database score)
    9  status                (T = true match)
    10 date
    11 interpro_accession    (optional, -iprlookup)
    12 interpro_description  (optional, -iprlookup)
    13 go_annotations        (optional, --goterms)
    14 pathways_annotations  (optional, --pathways)

Correction versus the original parse_interproscan.py: the original
only counted hits per `analysis` (member database) and discarded every
other field — signature accession/description, coordinates, score,
InterPro accession, GO terms, pathways were all dropped. This version
returns the full per-hit table (Rule E); counting by database is a
one-line groupby downstream, not a parsing decision (Rule H).

Usage:
    python interproscan.py --input sample.interpro.tsv --sample-id my_sample
"""

import argparse
import sys
from pathlib import Path
from typing import List, Optional

import pandas as pd
from common import ParserResult

__version__ = "1.0.0"

MANDATORY_COLUMNS = [
    "protein_accession", "md5", "seq_length", "analysis",
    "signature_accession", "signature_description", "start", "end",
    "score", "status", "date",
]
OPTIONAL_COLUMNS = [
    "interpro_accession", "interpro_description", "go_annotations", "pathways_annotations",
]
NUMERIC_COLUMNS = ["seq_length", "start", "end"]
MIN_FIELDS = len(MANDATORY_COLUMNS)
MAX_FIELDS = len(MANDATORY_COLUMNS) + len(OPTIONAL_COLUMNS)


def parse(input_path: str, sample_id: Optional[str] = None) -> ParserResult:
    """
    Parse a raw InterProScan TSV file.

    Parameters
    ----------
    input_path : str
        Path to the InterProScan .tsv output (headerless).
    sample_id : str, optional
        Identifier for the sample; attached to every row.

    Returns
    -------
    ParserResult
        .data has one row per domain/signature hit. MANDATORY_COLUMNS
        are always present; interpro_accession/description,
        go_annotations, and pathways_annotations are present only if
        this run's field count indicates they were included.
    """
    warnings: List[str] = []
    file_path = str(input_path)

    if not Path(file_path).exists():
        raise FileNotFoundError(f"InterProScan TSV not found: {file_path}")

    records = []
    max_fields_seen = MIN_FIELDS
    with open(file_path) as fh:
        for line_no, line in enumerate(fh, start=1):
            if not line.strip():
                continue
            fields = line.rstrip("\n").split("\t")
            if len(fields) < MIN_FIELDS:
                warnings.append(
                    f"Line {line_no}: expected at least {MIN_FIELDS} fields, "
                    f"got {len(fields)} — skipped."
                )
                continue
            if len(fields) > MAX_FIELDS:
                warnings.append(
                    f"Line {line_no}: {len(fields)} fields exceeds the documented "
                    f"maximum of {MAX_FIELDS} — extra trailing fields dropped. "
                    "This may mean InterProScan's TSV format has changed."
                )
                fields = fields[:MAX_FIELDS]
            max_fields_seen = max(max_fields_seen, len(fields))
            columns = MANDATORY_COLUMNS + OPTIONAL_COLUMNS[: len(fields) - MIN_FIELDS]
            records.append(dict(zip(columns, fields)))

    present_optional = OPTIONAL_COLUMNS[: max_fields_seen - MIN_FIELDS]
    if len(present_optional) < len(OPTIONAL_COLUMNS):
        missing = OPTIONAL_COLUMNS[len(present_optional):]
        warnings.append(
            f"Optional column(s) not present in this run's output, omitted: {missing} "
            "(depends on whether -iprlookup/--goterms/--pathways were used)."
        )

    output_columns = MANDATORY_COLUMNS + present_optional
    data = pd.DataFrame(records, columns=output_columns)

    for col in NUMERIC_COLUMNS:
        if col in data.columns:
            data[col] = pd.to_numeric(data[col], errors="coerce")

    if sample_id is not None:
        data.insert(0, "sample_id", sample_id)

    if data.empty:
        warnings.append("No domain/signature hits found in InterProScan output.")

    return ParserResult(
        data=data,
        sample_id=sample_id,
        source=file_path,
        parser="interproscan",
        parser_version=__version__,
        warnings=warnings,
        metadata={"tool": "InterProScan", "output_type": "tsv"},
    )


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def main():
    parser = argparse.ArgumentParser(
        description="Parse a raw InterProScan TSV file into canonical format."
    )
    parser.add_argument("--input", "-i", required=True, help="Path to InterProScan .tsv")
    parser.add_argument("--sample-id", "-s", default=None, help="Sample identifier")
    args = parser.parse_args()

    result = parse(args.input, args.sample_id)
    result.data.to_csv(sys.stdout, sep="\t", index=False)
    if result.warnings:
        for w in result.warnings:
            print(f"# WARNING: {w}", file=sys.stderr)


if __name__ == "__main__":
    main()
