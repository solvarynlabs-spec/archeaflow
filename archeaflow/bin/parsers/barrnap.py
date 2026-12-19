#!/usr/bin/env python3
"""
barrnap.py – ArcheaFlow parser for Barrnap GFF3 output.

Rewritten to ArcheaFlow Parser Contract v1.0 (see common.py). Notable
correction versus the original parse_barrnap.py:

  * The original discarded every GFF3 field except the rRNA type
    parsed out of the Name= attribute, returning only per-type counts.
    Coordinates, strand, score (e-value), and the rest of the
    attributes column were all dropped. This version returns the full
    per-feature table — one row per predicted rRNA gene — since
    counting by type is a one-line groupby downstream, not a parsing
    decision (Rules E, H).
  * `sample_id` is now a real parameter rather than derived from the
    filename via `gff.replace(".gff", "")`.

Barrnap GFF3 columns (standard 9-column GFF3, 0-indexed):
    0 seq_id      3 start   6 strand
    1 source      4 end     7 phase   (barrnap always writes ".")
    2 feature     5 score   8 attributes  (Name=...;product=...)

`rrna_type` and `product` are pulled out of the attributes column
(Name= and product=) since those are the two fields anything
downstream is likely to want directly; the full raw attributes string
is kept alongside them rather than replaced, so nothing barrnap wrote
is lost even if it added another key.

Usage:
    python barrnap.py --input genome.barrnap.gff3 --sample-id my_sample
"""

import argparse
import sys
from pathlib import Path
from typing import Dict, List, Optional

import pandas as pd
from common import ParserResult

__version__ = "1.0.0"

GFF3_COLUMNS = ["seq_id", "source", "feature", "start", "end", "score", "strand", "phase", "attributes"]
NUMERIC_COLUMNS = ["start", "end"]
REQUIRED_COLUMNS = ["seq_id", "start", "end", "rrna_type"]


def _parse_attributes(attr_string: str) -> Dict[str, str]:
    """Parse a GFF3 attributes column (';'-separated key=value pairs) into a dict."""
    result: Dict[str, str] = {}
    for part in attr_string.strip().split(";"):
        part = part.strip()
        if not part or "=" not in part:
            continue
        key, _, value = part.partition("=")
        result[key.strip()] = value.strip()
    return result


def parse(input_path: str, sample_id: Optional[str] = None) -> ParserResult:
    """
    Parse a Barrnap GFF3 output file.

    Parameters
    ----------
    input_path : str
        Path to the Barrnap GFF3 output.
    sample_id : str, optional
        Identifier for the sample; attached to every row.

    Returns
    -------
    ParserResult
        .data columns: sample_id, seq_id, start, end, strand, score,
        rrna_type, product, raw_attributes. One row per predicted
        rRNA gene.
    """
    warnings: List[str] = []
    file_path = str(input_path)

    if not Path(file_path).exists():
        raise FileNotFoundError(f"Barrnap GFF3 not found: {file_path}")

    records = []
    with open(file_path) as fh:
        for line_no, line in enumerate(fh, start=1):
            line = line.rstrip("\n")
            if not line.strip() or line.startswith("#"):
                continue
            fields = line.split("\t")
            if len(fields) != len(GFF3_COLUMNS):
                warnings.append(
                    f"Line {line_no}: expected {len(GFF3_COLUMNS)} GFF3 fields, "
                    f"got {len(fields)} — skipped."
                )
                continue
            row = dict(zip(GFF3_COLUMNS, fields))
            attrs = _parse_attributes(row.pop("attributes"))
            rrna_type = attrs.get("Name", "")
            if not rrna_type:
                warnings.append(
                    f"Line {line_no}: no Name= attribute found; rrna_type left empty."
                )
            record = {
                "seq_id": row["seq_id"],
                "start": row["start"],
                "end": row["end"],
                "strand": row["strand"],
                "score": row["score"],
                "rrna_type": rrna_type,
                "product": attrs.get("product", ""),
                "raw_attributes": ";".join(f"{k}={v}" for k, v in attrs.items()),
            }
            if sample_id is not None:
                record = {"sample_id": sample_id, **record}
            records.append(record)

    cols = (["sample_id"] if sample_id is not None else []) + [
        "seq_id", "start", "end", "strand", "score", "rrna_type", "product", "raw_attributes",
    ]
    data = pd.DataFrame(records, columns=cols)

    for col in NUMERIC_COLUMNS:
        if col in data.columns:
            data[col] = pd.to_numeric(data[col], errors="coerce")
    if "score" in data.columns:
        # Barrnap writes "." for features with no e-value; coerce leaves
        # those as NaN rather than fabricating a placeholder score.
        data["score"] = pd.to_numeric(data["score"], errors="coerce")

    if data.empty:
        warnings.append("No rRNA features found in Barrnap output.")

    return ParserResult(
        data=data,
        sample_id=sample_id,
        source=file_path,
        parser="barrnap",
        parser_version=__version__,
        warnings=warnings,
        metadata={"tool": "Barrnap", "output_type": "gff3"},
    )


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def main():
    parser = argparse.ArgumentParser(
        description="Parse a Barrnap GFF3 file into canonical format."
    )
    parser.add_argument("--input", "-i", required=True, help="Path to Barrnap GFF3 output")
    parser.add_argument("--sample-id", "-s", default=None, help="Sample identifier")
    args = parser.parse_args()

    result = parse(args.input, args.sample_id)
    result.data.to_csv(sys.stdout, sep="\t", index=False)
    if result.warnings:
        for w in result.warnings:
            print(f"# WARNING: {w}", file=sys.stderr)


if __name__ == "__main__":
    main()
