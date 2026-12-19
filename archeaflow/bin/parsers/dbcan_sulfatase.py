#!/usr/bin/env python3
"""
dbcan_sulfatase.py – ArcheaFlow parser for dbCAN diamond_out.sulfatase files.

Parses the native DIAMOND sulfatase output (SulfAtlas) and returns all
hits with canonical column names.  No e‑value filtering or family
aggregation is performed.

Header aliases for common variations are supported. Empty results
retain the canonical schema.

Fix applied in this revision (per parser-contract review round 2):
    The single flat `required_canonical` list has been split into
    REQUIRED_COLUMNS (semantically load-bearing — parse fails without
    them) and OPTIONAL_COLUMNS (coordinate/length fields — included
    when present, silently omitted when not, never fabricated).
"""

import argparse
import sys
from pathlib import Path
from typing import Dict, List, Optional

import pandas as pd
from common import ParserResult, find_column

__version__ = "1.1.0"

#: The native filenames dbCAN writes for its SulfAtlas search, in preference
#: order. dbCAN 5.x writes `diamond.out.sulfatlas`; 4.x wrote
#: `diamond.out.sulfatase`. This version-split is parser-owned knowledge
#: (AF-3): a builder searches for whichever spelling the parser names, and
#: three legacy scripts each guessing a different spelling is exactly the
#: drift this rule exists to end.
NATIVE_FILENAMES = ("diamond.out.sulfatlas", "diamond.out.sulfatase")

# Known column aliases (original dbCAN names and alternative spellings)
COLUMN_ALIASES: Dict[str, List[str]] = {
    "sul_id":        ["Sul ID", "sul_id", "Sul_ID", "SUL_ID"],
    "sul_length":    ["Sul Length", "sul_length", "Sul_Length"],
    "target_id":     ["Target ID", "target_id", "Target_ID", "TARGET_ID"],
    "target_length": ["Target Length", "target_length", "Target_Length"],
    "evalue":        ["EVALUE", "evalue", "E-value"],
    "sul_start":     ["Sul START", "sul_start", "Sul_START"],
    "sul_end":       ["Sul END", "sul_end", "Sul_END"],
    "qstart":        ["QSTART", "qstart"],
    "qend":          ["QEND", "qend"],
    "coverage":      ["COVERAGE", "coverage"],
    "database":      ["Database", "database"],
}

# Ensure every canonical name maps to itself as a fallback
for canonic, aliases in COLUMN_ALIASES.items():
    if canonic not in aliases:
        aliases.append(canonic)

# Semantically load-bearing: identifies the hit and its confidence.
# Parsing fails with a clear error if any of these are missing.
#
# `database` was REQUIRED here and is not (G1 follow-up, 2026-08). Verified
# against dbCAN 5.x's own output contract
# (dbcan/constants/diamond_constants.py::SULFATLAS_COLUMN_NAMES): the
# columns it writes to diamond.out.sulfatase are Sul ID, Sul Length,
# Target ID, Target Length, EVALUE, Sul START, Sul END, QSTART, QEND,
# COVERAGE -- ten columns, no Database. Requiring it made this parser
# unable to read any real dbCAN 5.x sulfatase output at all.
#
# It is now optional, and when absent the column is left MISSING rather
# than filled in. dbCAN 5.x searches sulfatlas_db.dmnd, so "SulfATLAS"
# would be a defensible guess -- but the file does not say so, and a
# provenance field that the source never asserted is exactly the kind of
# quietly-invented value this pipeline refuses to produce. The warning
# names the omission instead.
REQUIRED_COLUMNS = ["sul_id", "target_id", "evalue", "coverage"]

# Coordinate/length fields — genuinely useful when present, but their
# absence doesn't make a row unusable. Included only when found; never
# fabricated or defaulted to a placeholder.
OPTIONAL_COLUMNS = [
    "sul_length", "target_length", "sul_start", "sul_end", "qstart", "qend",
    "database",
]


def parse(input_path: str, sample_id: Optional[str] = None) -> ParserResult:
    """
    Parse a diamond_out.sulfatase file.

    Parameters
    ----------
    input_path : str
        Path to the sulfatase output file.
    sample_id : str, optional
        Sample identifier; added to every row.

    Returns
    -------
    ParserResult
        .data contains REQUIRED_COLUMNS always, plus whichever of
        OPTIONAL_COLUMNS were present in the source file.
    """
    warnings: List[str] = []
    file_path = str(input_path)

    if not Path(file_path).exists():
        raise FileNotFoundError(f"Sulfatase file not found: {file_path}")

    # Read the tab‑separated file
    try:
        df = pd.read_csv(file_path, sep="\t", dtype=str, keep_default_na=False)
    except Exception as exc:
        raise ValueError(f"Failed to read sulfatase file: {exc}")

    # Map known columns using aliases
    rename_map = {}
    for canonic, aliases in COLUMN_ALIASES.items():
        found = find_column(df, aliases)
        if found:
            rename_map[found] = canonic
    df.rename(columns=rename_map, inplace=True)

    # Required columns must all be present after alias mapping
    missing_required = [c for c in REQUIRED_COLUMNS if c not in df.columns]
    if missing_required:
        raise ValueError(
            f"Sulfatase file missing required columns after alias mapping: {missing_required}. "
            f"Present columns: {list(df.columns)}"
        )

    if "database" not in df.columns:
        warnings.append(
            "No 'Database' column present (dbCAN 5.x does not write one to "
            "diamond.out.sulfatase). The source database is NOT inferred: the "
            "field is left missing rather than filled with an assumed value."
        )

    # Optional columns: keep whichever are present, note which aren't
    present_optional = [c for c in OPTIONAL_COLUMNS if c in df.columns]
    missing_optional = [c for c in OPTIONAL_COLUMNS if c not in df.columns]
    if missing_optional:
        warnings.append(
            f"Optional column(s) not present, omitted from output: {missing_optional}"
        )

    output_cols = REQUIRED_COLUMNS + present_optional
    if sample_id is not None:
        df["sample_id"] = sample_id
        output_cols = ["sample_id"] + output_cols

    df = df[output_cols]

    if df.empty:
        warnings.append("Sulfatase file contains no hits.")
        empty_df = pd.DataFrame(columns=output_cols)
        return ParserResult(
            data=empty_df,
            sample_id=sample_id,
            source=file_path,
            parser="dbcan_sulfatase",
            parser_version=__version__,
            warnings=warnings,
            metadata={"tool": "dbCAN", "output_type": "sulfatase"},
        )

    return ParserResult(
        data=df,
        sample_id=sample_id,
        source=file_path,
        parser="dbcan_sulfatase",
        parser_version=__version__,
        warnings=warnings,
        metadata={"tool": "dbCAN", "output_type": "sulfatase"},
    )


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def main():
    parser = argparse.ArgumentParser(
        description="Parse diamond_out.sulfatase into canonical format."
    )
    parser.add_argument("--input", "-i", required=True, help="Path to diamond_out.sulfatase")
    parser.add_argument("--sample-id", "-s", default=None, help="Sample identifier")
    args = parser.parse_args()

    result = parse(args.input, args.sample_id)
    result.data.to_csv(sys.stdout, sep="\t", index=False)
    if result.warnings:
        for w in result.warnings:
            print(f"# WARNING: {w}", file=sys.stderr)


if __name__ == "__main__":
    main()
