#!/usr/bin/env python3
"""
checkm2.py – ArcheaFlow parser for CheckM2 quality_report.tsv.

Rewritten to ArcheaFlow Parser Contract v1.0 (see common.py). Notable
correction versus the original parse_checkm2.py:

  * The original wrote CheckM2's `Completeness_Model_Used` column
    (a categorical value like "Neural Network (Specific Model)") into
    a field it called `quality_score` — that is not a score at all,
    just which of CheckM2's two models was used for that genome. This
    parser keeps `completeness_model_used` as the categorical string
    it is, and does NOT fabricate a composite quality score. CheckM2
    itself doesn't output one; any completeness/contamination-based
    scoring rule (e.g. MIMAG-style completeness - 5*contamination) is
    an engine-layer decision, not a parsing one (Rule I).
  * CheckM2's real completeness column is `Completeness` by default,
    or `Completeness_General` + `Completeness_Specific` when CheckM2
    was run with `--allmodels`. The original only ever looked for
    "Completeness" and silently wrote "NA" for --allmodels runs.
  * Every other native CheckM2 column (contamination, coding density,
    N50, genome size, GC content, contig counts, ...) is now preserved
    rather than discarded — the original kept only 3 of CheckM2's ~13
    columns (Rule E).

Usage:
    python checkm2.py --input quality_report.tsv --sample-id my_sample
"""

import argparse
import sys
from pathlib import Path
from typing import Dict, List, Optional

import pandas as pd
from common import ParserResult, find_column, read_table, to_snake_case

__version__ = "1.0.0"

NAME_COL_ALIASES = ["Name"]

COLUMN_ALIASES: Dict[str, List[str]] = {
    "completeness":            ["Completeness", "Completeness_General"],
    "completeness_specific":   ["Completeness_Specific"],
    "contamination":           ["Contamination"],
    "completeness_model_used": ["Completeness_Model_Used"],
    "translation_table_used":  ["Translation_Table_Used"],
    "coding_density":          ["Coding_Density"],
    "contig_n50":              ["Contig_N50"],
    "average_gene_length":     ["Average_Gene_Length"],
    "genome_size":             ["Genome_Size"],
    "gc_content":              ["GC_Content"],
    "total_coding_sequences":  ["Total_Coding_Sequences"],
    "total_contigs":           ["Total_Contigs"],
    "max_contig_length":       ["Max_Contig_Length"],
    "additional_notes":        ["Additional_Notes"],
}

# completeness/contamination are the two numbers CheckM2 exists to
# produce; everything else is genuinely optional (varies with
# --allmodels, --genes, CheckM2 version).
REQUIRED_COLUMNS = ["completeness", "contamination"]
NUMERIC_COLUMNS = [
    "completeness", "completeness_specific", "contamination",
    "coding_density", "contig_n50", "average_gene_length", "genome_size",
    "gc_content", "total_coding_sequences", "total_contigs", "max_contig_length",
]


def parse(input_path: str, sample_id: Optional[str] = None) -> ParserResult:
    """
    Parse a CheckM2 quality_report.tsv.

    Parameters
    ----------
    input_path : str
        Path to quality_report.tsv.
    sample_id : str, optional
        Sample identifier override — only applied when the report has
        exactly one row (same convention as the quast parser).

    Returns
    -------
    ParserResult
        .data has one row per genome, with `completeness` and
        `contamination` always present, every other CheckM2 column
        preserved when CheckM2 wrote it, and `completeness_model_used`
        kept as the categorical string it is (never treated as numeric).
    """
    warnings: List[str] = []
    file_path = str(input_path)

    if not Path(file_path).exists():
        raise FileNotFoundError(f"CheckM2 report not found: {file_path}")

    try:
        df = read_table(file_path)
    except Exception as exc:
        raise ValueError(f"Failed to read CheckM2 report: {exc}")

    if df.empty:
        raise ValueError(f"CheckM2 report has no data rows: {file_path}")

    name_col = find_column(df, NAME_COL_ALIASES)
    if name_col is None:
        raise ValueError(
            f"No 'Name' column found in CheckM2 report. Columns: {list(df.columns)}"
        )

    rename_map: Dict[str, str] = {}
    for canonical, aliases in COLUMN_ALIASES.items():
        found = find_column(df, aliases)
        if found:
            rename_map[found] = canonical
    df = df.rename(columns={name_col: "assembly_name", **rename_map})

    # Anything left over gets a snake_case pass-through name (Rule E).
    known = {"assembly_name", *COLUMN_ALIASES.keys()}
    leftover_rename = {c: to_snake_case(c) for c in df.columns if c not in known}
    df = df.rename(columns=leftover_rename)

    missing_required = [c for c in REQUIRED_COLUMNS if c not in df.columns]
    if missing_required:
        raise ValueError(
            f"CheckM2 report missing required column(s): {missing_required}. "
            f"Present columns: {list(df.columns)}"
        )

    for col in NUMERIC_COLUMNS:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")

    if sample_id is not None:
        if len(df) == 1:
            df.insert(0, "sample_id", sample_id)
            if df.loc[0, "assembly_name"] != sample_id:
                warnings.append(
                    f"sample_id override '{sample_id}' differs from CheckM2's "
                    f"Name field '{df.loc[0, 'assembly_name']}' — both are kept "
                    f"(sample_id, assembly_name)."
                )
        else:
            warnings.append(
                f"sample_id override '{sample_id}' ignored: report has "
                f"{len(df)} rows, so it can't apply to a single genome. "
                "Using the native Name column per row instead."
            )
            df.insert(0, "sample_id", df["assembly_name"])
    else:
        df.insert(0, "sample_id", df["assembly_name"])

    return ParserResult(
        data=df,
        sample_id=sample_id,
        source=file_path,
        parser="checkm2",
        parser_version=__version__,
        warnings=warnings,
        metadata={"tool": "CheckM2", "output_type": "quality_report"},
    )


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def main():
    parser = argparse.ArgumentParser(
        description="Parse CheckM2 quality_report.tsv into canonical format."
    )
    parser.add_argument("--input", "-i", required=True, help="Path to quality_report.tsv")
    parser.add_argument("--sample-id", "-s", default=None, help="Sample identifier")
    args = parser.parse_args()

    result = parse(args.input, args.sample_id)
    result.data.to_csv(sys.stdout, sep="\t", index=False)
    if result.warnings:
        for w in result.warnings:
            print(f"# WARNING: {w}", file=sys.stderr)


if __name__ == "__main__":
    main()
