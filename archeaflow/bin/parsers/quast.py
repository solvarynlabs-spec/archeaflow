#!/usr/bin/env python3
"""
quast.py – ArcheaFlow parser for QUAST transposed_report.tsv.

Rewritten to ArcheaFlow Parser Contract v1.0 (see common.py). Notable
corrections versus the original parse_quast.py:

  * QUAST's threshold-family columns ("Total length", "Total length
    (>= 0 bp)", "Total length (>= 1000 bp)", ...) vary by QUAST version
    and by which --min-contig threshold was used. The original parser
    only ever looked for the exact string "Total length" and silently
    wrote "NA" for any report that used a thresholded header instead.
    COLUMN_ALIASES now covers the common threshold variants.
  * The original returned exactly 6 metrics and dropped everything
    else QUAST reports (largest contig, N75/L50/L75, N's per 100 kbp,
    GC content edge cases, misassembly counts when a reference was
    supplied, ...). Per Rule E, this version preserves every column
    QUAST wrote: well-known ones get a canonical alias, anything else
    is passed through with a snake_case name rather than discarded.
  * `sample_id` is now a real override parameter rather than always
    being read from the "Assembly" column. If QUAST's transposed
    report has exactly one row and sample_id is supplied, it's used
    (with the native value kept alongside as `assembly_name` for
    provenance). With more than one row (a multi-assembly QUAST run)
    a sample_id override doesn't unambiguously apply to a single row,
    so it's ignored with a warning and the native Assembly column is
    used per row instead — same as the original behaviour.

Usage:
    python quast.py --input transposed_report.tsv --sample-id my_sample
"""

import argparse
import sys
from pathlib import Path
from typing import Dict, List, Optional

import pandas as pd
from common import ParserResult, find_column, read_table, to_snake_case

__version__ = "1.0.0"

ASSEMBLY_COL_ALIASES = ["Assembly"]

# Well-known QUAST metrics. Several accept a threshold-qualified
# variant because QUAST appends "(>= N bp)" depending on version/
# --min-contig; the unqualified name is tried first.
COLUMN_ALIASES: Dict[str, List[str]] = {
    "total_length":   ["Total length", "Total length (>= 0 bp)"],
    "n_contigs":      ["# contigs", "# contigs (>= 0 bp)"],
    "largest_contig": ["Largest contig"],
    "gc_percent":     ["GC (%)"],
    "n50":            ["N50"],
    "n75":            ["N75"],
    "l50":            ["L50"],
    "l75":            ["L75"],
    "n_per_100kbp":   ["N's per 100 kbp"],
    "n_genes":        ["# genes"],
    "n_operons":      ["# operons"],
    "n_predicted_genes": ["# predicted genes"],
}

REQUIRED_COLUMNS = ["total_length", "n_contigs", "n50"]


def parse(input_path: str, sample_id: Optional[str] = None) -> ParserResult:
    """
    Parse a QUAST transposed_report.tsv.

    Parameters
    ----------
    input_path : str
        Path to transposed_report.tsv.
    sample_id : str, optional
        Sample identifier override — only applied when the report has
        exactly one row (see module docstring).

    Returns
    -------
    ParserResult
        .data has one row per assembly in the report, with
        REQUIRED_COLUMNS always present, every other recognised QUAST
        metric present when QUAST reported it, and any column QUAST
        wrote that isn't in COLUMN_ALIASES passed through under a
        snake_case name so nothing is silently dropped.
    """
    warnings: List[str] = []
    file_path = str(input_path)

    if not Path(file_path).exists():
        raise FileNotFoundError(f"QUAST report not found: {file_path}")

    try:
        df = read_table(file_path)
    except Exception as exc:
        raise ValueError(f"Failed to read QUAST report: {exc}")

    if df.empty:
        raise ValueError(f"QUAST report has no data rows: {file_path}")

    assembly_col = find_column(df, ASSEMBLY_COL_ALIASES)
    if assembly_col is None:
        raise ValueError(
            f"No 'Assembly' column found in QUAST report. Columns: {list(df.columns)}"
        )

    # Resolve known metric aliases -> canonical names
    rename_map: Dict[str, str] = {}
    for canonical, aliases in COLUMN_ALIASES.items():
        found = find_column(df, aliases)
        if found:
            rename_map[found] = canonical
    df = df.rename(columns={assembly_col: "assembly_name", **rename_map})

    # Anything left over gets a snake_case pass-through name so no
    # QUAST column is silently dropped (Rule E).
    known = {"assembly_name", *COLUMN_ALIASES.keys()}
    leftover_rename = {
        c: to_snake_case(c) for c in df.columns if c not in known
    }
    df = df.rename(columns=leftover_rename)

    missing_required = [c for c in REQUIRED_COLUMNS if c not in df.columns]
    if missing_required:
        raise ValueError(
            f"QUAST report missing required column(s) after alias resolution: "
            f"{missing_required}. Present columns: {list(df.columns)}"
        )

    # Numeric coercion for every recognised numeric metric that's present
    numeric_cols = [c for c in COLUMN_ALIASES if c in df.columns]
    for col in numeric_cols:
        df[col] = pd.to_numeric(df[col], errors="coerce")

    # sample_id handling
    if sample_id is not None:
        if len(df) == 1:
            df.insert(0, "sample_id", sample_id)
            if df.loc[0, "assembly_name"] != sample_id:
                warnings.append(
                    f"sample_id override '{sample_id}' differs from QUAST's "
                    f"Assembly name '{df.loc[0, 'assembly_name']}' — both are kept "
                    f"(sample_id, assembly_name)."
                )
        else:
            warnings.append(
                f"sample_id override '{sample_id}' ignored: report has "
                f"{len(df)} rows, so it can't apply to a single assembly. "
                "Using the native Assembly column per row instead."
            )
            df.insert(0, "sample_id", df["assembly_name"])
    else:
        df.insert(0, "sample_id", df["assembly_name"])

    return ParserResult(
        data=df,
        sample_id=sample_id,
        source=file_path,
        parser="quast",
        parser_version=__version__,
        warnings=warnings,
        metadata={"tool": "QUAST", "output_type": "transposed_report"},
    )


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def main():
    parser = argparse.ArgumentParser(
        description="Parse QUAST transposed_report.tsv into canonical format."
    )
    parser.add_argument("--input", "-i", required=True, help="Path to transposed_report.tsv")
    parser.add_argument("--sample-id", "-s", default=None, help="Sample identifier")
    args = parser.parse_args()

    result = parse(args.input, args.sample_id)
    result.data.to_csv(sys.stdout, sep="\t", index=False)
    if result.warnings:
        for w in result.warnings:
            print(f"# WARNING: {w}", file=sys.stderr)


if __name__ == "__main__":
    main()
