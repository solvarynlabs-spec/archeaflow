#!/usr/bin/env python3
r"""
busco.py – ArcheaFlow parser for BUSCO short_summary.txt.

Rewritten to ArcheaFlow Parser Contract v1.0 (see common.py). The
original parse_busco.py had three real correctness bugs, found by
checking its regexes against actual BUSCO output (v3–v6 all share the
same summary-line format):

  1. `sample_id` was derived with `re.search(r"in (.+?)_odb10", line)`.
     No line in a real short_summary.txt matches "in X_odb10" — the
     lineage line reads "# The lineage dataset is: bacteria_odb10 ...",
     with no "in " immediately before the name. This regex was
     effectively dead code; sample_id silently stayed "unknown" for
     every real report. Replaced with an explicit sample_id parameter
     (same convention as the quast/checkm2 parsers).

  2. `"complete_single"` was assigned `m.group(1)` from
     `r"C:(\d+\.?\d*)%\[S:(\d+\.?\d*)%"` — group(1) is the *overall*
     Complete percentage (C), group(2) is Single-copy (S). The
     original silently stored the overall Complete% under a field
     named "single copy", conflating two different numbers.

  3. `r"Total BUSCO groups searched:\s+(\d+)"` assumes "label: count",
     but BUSCO writes "count<whitespace>label" (e.g.
     "124\tTotal BUSCO groups searched"), so this regex never matched
     and total_buscos silently stayed 0.

This version parses both the compact notation line
(`C:77.4%[S:73.4%,D:4.0%],F:16.9%,M:5.7%,n:124`) for percentages/n,
and the six absolute-count lines below it, keeping all of it — BUSCO
doesn't report much, and dropping either the percentages or the counts
would be silent information loss (Rule E).

Usage:
    python busco.py --input short_summary.txt --sample-id my_sample
"""

import argparse
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional

import pandas as pd
from common import ParserResult

__version__ = "1.0.0"

VERSION_PATTERN  = re.compile(r"^#\s*BUSCO version is:\s*(\S+)")
LINEAGE_PATTERN  = re.compile(r"^#\s*The lineage dataset is:\s*(\S+)")
INPUT_PATTERN    = re.compile(
    r"^#\s*Summarized benchmarking in BUSCO notation for(?: file)?\s+(\S+)"
)
NOTATION_PATTERN = re.compile(
    r"C:(?P<c>\d+\.?\d*)%\[S:(?P<s>\d+\.?\d*)%,D:(?P<d>\d+\.?\d*)%\],"
    r"F:(?P<f>\d+\.?\d*)%,M:(?P<m>\d+\.?\d*)%,n:(?P<n>\d+)"
)
# Absolute-count lines: "<int>  <label...> (<letter>)"
COUNT_LINE_PATTERN = re.compile(r"^\s*(\d+)\s+.*\((C|S|D|F|M)\)\s*$")
TOTAL_LINE_PATTERN = re.compile(r"^\s*(\d+)\s+Total BUSCO groups searched\s*$", re.IGNORECASE)

COUNT_LETTER_TO_FIELD = {
    "C": "complete_count",
    "S": "single_count",
    "D": "duplicated_count",
    "F": "fragmented_count",
    "M": "missing_count",
}

REQUIRED_FIELDS = [
    "complete_percent", "single_percent", "duplicated_percent",
    "fragmented_percent", "missing_percent", "n_total",
]


def parse(input_path: str, sample_id: Optional[str] = None) -> ParserResult:
    """
    Parse a BUSCO short_summary.txt / short_summary.specific.*.txt.

    Parameters
    ----------
    input_path : str
        Path to the BUSCO short summary file.
    sample_id : str, optional
        Sample identifier; attached to the single output row. BUSCO's
        own summary does not reliably state the sample name across
        versions, so this is not derived from the file — pass it in.

    Returns
    -------
    ParserResult
        .data has exactly one row: percentages and n (always present,
        from the compact notation line), absolute counts and BUSCO
        version/lineage/input-file metadata (present when the summary
        included them).
    """
    warnings: List[str] = []
    file_path = str(input_path)

    if not Path(file_path).exists():
        raise FileNotFoundError(f"BUSCO summary not found: {file_path}")

    record: Dict[str, object] = {}

    with open(file_path) as fh:
        lines = fh.readlines()

    for line in lines:
        if "busco_version" not in record:
            m = VERSION_PATTERN.search(line)
            if m:
                record["busco_version"] = m.group(1)
                continue
        if "lineage_dataset" not in record:
            m = LINEAGE_PATTERN.search(line)
            if m:
                record["lineage_dataset"] = m.group(1)
                continue
        if "input_file" not in record:
            m = INPUT_PATTERN.search(line)
            if m:
                record["input_file"] = m.group(1)
                continue

        m = NOTATION_PATTERN.search(line)
        if m:
            record["complete_percent"]    = float(m.group("c"))
            record["single_percent"]      = float(m.group("s"))
            record["duplicated_percent"]  = float(m.group("d"))
            record["fragmented_percent"]  = float(m.group("f"))
            record["missing_percent"]     = float(m.group("m"))
            record["n_total"]             = int(m.group("n"))
            continue

        m = TOTAL_LINE_PATTERN.match(line)
        if m:
            record["total_buscos"] = int(m.group(1))
            continue

        m = COUNT_LINE_PATTERN.match(line)
        if m:
            count, letter = m.group(1), m.group(2)
            record[COUNT_LETTER_TO_FIELD[letter]] = int(count)

    missing_required = [f for f in REQUIRED_FIELDS if f not in record]
    if missing_required:
        raise ValueError(
            f"Could not find BUSCO notation line (C:...%[S:...%,D:...%],...) "
            f"in {file_path}; missing derived field(s): {missing_required}"
        )

    optional_present = [
        f for f in (
            "busco_version", "lineage_dataset", "input_file", "total_buscos",
            *COUNT_LETTER_TO_FIELD.values(),
        )
        if f not in record
    ]
    if optional_present:
        warnings.append(
            f"BUSCO summary did not include: {optional_present} "
            "(varies by BUSCO version/mode); omitted from output."
        )

    if sample_id is not None:
        record = {"sample_id": sample_id, **record}

    ordered_cols = (["sample_id"] if sample_id is not None else []) + [
        "busco_version", "lineage_dataset", "input_file",
        "complete_percent", "single_percent", "duplicated_percent",
        "fragmented_percent", "missing_percent", "n_total",
        "complete_count", "single_count", "duplicated_count",
        "fragmented_count", "missing_count", "total_buscos",
    ]
    present_cols = [c for c in ordered_cols if c in record]
    data = pd.DataFrame([record])[present_cols]

    return ParserResult(
        data=data,
        sample_id=sample_id,
        source=file_path,
        parser="busco",
        parser_version=__version__,
        warnings=warnings,
        metadata={"tool": "BUSCO", "output_type": "short_summary"},
    )


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def main():
    parser = argparse.ArgumentParser(
        description="Parse a BUSCO short_summary.txt into canonical format."
    )
    parser.add_argument("--input", "-i", required=True, help="Path to short_summary.txt")
    parser.add_argument("--sample-id", "-s", default=None, help="Sample identifier")
    args = parser.parse_args()

    result = parse(args.input, args.sample_id)
    result.data.to_csv(sys.stdout, sep="\t", index=False)
    if result.warnings:
        for w in result.warnings:
            print(f"# WARNING: {w}", file=sys.stderr)


if __name__ == "__main__":
    main()
