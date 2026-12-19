#!/usr/bin/env python3
"""
dbcan_cgc.py – ArcheaFlow parser for dbCAN CGC pipeline output.

Handles two distinct file types:
    - cgc_standard_out.tsv          (gene‑level CGC annotations)
    - cgc_standard_out_summary.tsv  (cluster‑level summary)

The packed annotation grammar (TYPE|HIT+TYPE|HIT) is correctly parsed
and all domain types (CAZyme, TC, TF, Sulfatase, Peptidase, …) are
returned as separate records.  No aggregation or family collapsing is
performed.

All original tokens are preserved (raw_hit) alongside the cleaned form.
Non‑CAZy tokens are never dropped – they are passed through with a
warning for downstream inspection.

Fix applied in this revision (per parser-contract review round 2):
    `.upper()` was previously applied unconditionally when cleaning
    CAZyme tokens. CAZy family identifiers have not been established
    as case-insensitive, so `annotation_hit` now preserves source case
    exactly, matching `raw_hit` apart from the e-value suffix strip.
    If case-insensitivity is later confirmed to be safe/desirable for
    a specific downstream use, normalize at that point (engine/builder
    layer), not here.
"""

import argparse
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional

import pandas as pd
from common import ParserResult, find_column, read_table

__version__ = "1.1.0"

# The native filename dbCAN writes for its CGC gene-level annotations. AF-3: a
# builder locates a CGC file by asking this parser, so a dbCAN rename is fixed
# here and nowhere else. The cluster-level summary carries the separate
# `cgc_standard_out_summary.tsv` name.
CGC_GENES_FILENAME = "cgc_standard_out.tsv"

# ---------------------------------------------------------------------------
# Constants from the legacy CGC matrix builder
# ---------------------------------------------------------------------------
GENE_ANNOTATION_COLS = ["Gene Annotation", "Protein Family"]
GENE_ID_ALIASES = ["gene id", "protein id", "query", "seq id", "id"]

CGC_ID_ALIASES = ["CGC#", "CGC ID", "cgc_id", "cluster id"]
GENE_TYPE_ALIASES = ["Gene Type", "gene_type", "type"]
CONTIG_ID_ALIASES = ["Contig ID", "contig_id", "contig"]
GENE_START_ALIASES = ["Gene Start", "gene_start", "start"]
GENE_STOP_ALIASES = ["Gene Stop", "gene_stop", "stop"]
GENE_STRAND_ALIASES = ["Gene Strand", "gene_strand", "strand"]

# Genes file: both columns are semantically required — without an
# annotation cell there's nothing to parse, and without a gene id the
# rows can't be attributed to a gene.
GENES_REQUIRED = ("annotation", "gene_id")

# Only used to strip the e‑value rank suffix – never to filter families
EVALUE_SUFFIX_PATTERN = re.compile(r"_e\d+$", re.IGNORECASE)

# Summary column mapping (preserves original columns but canonicalises known ones)
SUMMARY_COLUMN_MAP = {
    "CGC ID":          "cgc_id",
    "Genes":           "genes",
    "CAZymes":         "cazymes",
    "TC":              "tc",
    "TF":              "tf",
    "STP":             "stp",
    "Sulfatase":       "sulfatase",
    "Peptidase":       "peptidase",
    "Signatures":      "signatures",
    "Length (bp)":     "length_bp",
}
# Required at the cluster level: a summary row that isn't even
# identifiable by cgc_id isn't usable. Everything else (gene/domain
# counts) is optional — dbCAN versions have added/renamed count
# columns before and likely will again.
SUMMARY_REQUIRED = ("cgc_id",)
SUMMARY_OPTIONAL = (
    "genes", "cazymes", "tc", "tf", "stp", "sulfatase", "peptidase",
    "signatures", "length_bp",
)


def parse_annotation_cell(cell: str) -> List[Dict[str, str]]:
    """
    Parse a single 'Gene Annotation' cell and return a list of dicts:
        {"annotation_type": ..., "annotation_hit": ..., "raw_hit": ...}

    The cell format is:
        TYPE|HIT[|HIT...] + TYPE|HIT...

    All domain types are returned.  For CAZyme tokens, the e‑value rank
    suffix (_e12) is stripped from `annotation_hit`, but the original
    token is preserved in `raw_hit`. Case and subfamilies are kept
    exactly as dbCAN wrote them.
    """
    if not cell or str(cell).strip().lower() in ("null", "-", "none", ""):
        return []

    records: List[Dict[str, str]] = []
    for segment in str(cell).split("+"):
        segment = segment.strip()
        if not segment or "|" not in segment:
            continue

        parts = segment.split("|")
        domain_type = parts[0].strip()
        hits = parts[1:]

        if not hits:
            continue

        for hit in hits:
            hit = hit.strip()
            if not hit:
                continue

            raw_hit = hit  # preserve the exact token from the file

            if domain_type.upper() == "CAZYME":
                # Strip e‑value rank suffix (dbCAN artefact) only —
                # case is left exactly as written.
                cleaned_hit = EVALUE_SUFFIX_PATTERN.sub("", hit)
            else:
                # Non‑CAZyme: keep as‑is
                cleaned_hit = hit

            records.append({
                "annotation_type": domain_type,
                "annotation_hit": cleaned_hit,
                "raw_hit": raw_hit,
            })

    return records


def parse(input_path: str, sample_id: Optional[str] = None,
          file_type: str = "genes") -> ParserResult:
    """
    Parse a dbCAN CGC output file.

    Parameters
    ----------
    input_path : str
        Path to cgc_standard_out.tsv or cgc_standard_out_summary.tsv.
    sample_id : str, optional
        Sample identifier.
    file_type : {"genes", "membership", "summary"}
        Which type of CGC file is being parsed.

    Returns
    -------
    ParserResult
    """
    if file_type not in ("genes", "membership", "summary"):
        raise ValueError(
            "file_type must be 'genes', 'membership', or 'summary'"
        )

    if file_type == "genes":
        return _parse_genes(input_path, sample_id)
    elif file_type == "membership":
        return _parse_membership(input_path, sample_id)
    else:
        return _parse_summary(input_path, sample_id)


def _parse_genes(file_path: str, sample_id: Optional[str]) -> ParserResult:
    """Parse the gene‑level CGC output."""
    warnings: List[str] = []
    file_path = str(file_path)

    if not Path(file_path).exists():
        raise FileNotFoundError(f"Gene‑level CGC file not found: {file_path}")

    try:
        df = read_table(file_path)
    except Exception as exc:
        raise ValueError(f"Failed to read CGC gene file: {exc}")

    # Annotation column
    annot_col = find_column(df, GENE_ANNOTATION_COLS)
    if annot_col is None:
        raise ValueError(
            f"No annotation column found. Expected one of {GENE_ANNOTATION_COLS}, "
            f"got {list(df.columns)}"
        )

    # Gene ID column – strict, no positional fallback
    gene_col = find_column(df, GENE_ID_ALIASES)
    if gene_col is None:
        raise ValueError(
            f"No gene/protein ID column found. Looked for {GENE_ID_ALIASES}. "
            f"Columns: {list(df.columns)}"
        )

    records = []
    for _, row in df.iterrows():
        gene_id = str(row[gene_col]).strip()
        cell = str(row[annot_col]).strip()
        pairs = parse_annotation_cell(cell)
        for item in pairs:
            records.append({
                "sample_id": sample_id,
                "gene_id": gene_id,
                "annotation_type": item["annotation_type"],
                "annotation_hit": item["annotation_hit"],
                "raw_hit": item["raw_hit"],
            })

    if not records:
        warnings.append("No CGC annotations found in the gene‑level file.")

    data = pd.DataFrame(
        records,
        columns=["sample_id", "gene_id", "annotation_type", "annotation_hit", "raw_hit"],
    )

    # Warn if any non‑CAZyme types appear – purely informational
    non_cazyme = data[~data["annotation_type"].str.upper().isin(["CAZYME"])]
    if not non_cazyme.empty:
        types = non_cazyme["annotation_type"].unique().tolist()
        warnings.append(
            f"Non‑CAZyme annotation types found: {types}. "
            "All tokens preserved; downstream filtering is up to builders."
        )

    return ParserResult(
        data=data,
        sample_id=sample_id,
        source=file_path,
        parser="dbcan_cgc_genes",
        parser_version=__version__,
        warnings=warnings,
        metadata={"tool": "dbCAN", "output_type": "cgc_genes"},
    )



def _parse_membership(
    file_path: str,
    sample_id: Optional[str],
) -> ParserResult:
    """Parse all CGC member genes from cgc_standard_out.tsv.

    Unlike ``file_type='genes'``, this view preserves every CGC member,
    including rows whose Gene Annotation is null. It is therefore suitable
    for cluster membership and aggregate CGC metrics.
    """
    warnings: List[str] = []
    file_path = str(file_path)

    if not Path(file_path).exists():
        raise FileNotFoundError(
            f"CGC gene-level file not found: {file_path}"
        )

    try:
        df = read_table(file_path)
    except Exception as exc:
        raise ValueError(f"Failed to read CGC gene file: {exc}")

    cgc_col = find_column(df, CGC_ID_ALIASES)
    gene_col = find_column(df, GENE_ID_ALIASES)
    gene_type_col = find_column(df, GENE_TYPE_ALIASES)
    contig_col = find_column(df, CONTIG_ID_ALIASES)
    start_col = find_column(df, GENE_START_ALIASES)
    stop_col = find_column(df, GENE_STOP_ALIASES)
    strand_col = find_column(df, GENE_STRAND_ALIASES)
    annot_col = find_column(df, GENE_ANNOTATION_COLS)

    missing = []
    if cgc_col is None:
        missing.append("CGC ID")
    if gene_col is None:
        missing.append("gene/protein ID")
    if start_col is None:
        missing.append("Gene Start")
    if stop_col is None:
        missing.append("Gene Stop")

    if missing:
        raise ValueError(
            f"CGC membership file is missing required columns: {missing}. "
            f"Columns: {list(df.columns)}"
        )

    records = []

    for _, row in df.iterrows():
        cgc_id = str(row[cgc_col]).strip()
        gene_id = str(row[gene_col]).strip()

        if not cgc_id or cgc_id.lower() in {"nan", "null", "none"}:
            continue

        if not gene_id or gene_id.lower() in {"nan", "null", "none"}:
            continue

        def value_or_na(column):
            if column is None:
                return pd.NA
            value = row[column]
            if pd.isna(value):
                return pd.NA
            text = str(value).strip()
            if text.lower() in {"", "nan", "null", "none"}:
                return pd.NA
            return text

        records.append(
            {
                "sample_id": sample_id,
                "cgc_id": cgc_id,
                "gene_id": gene_id,
                "gene_type": value_or_na(gene_type_col),
                "contig_id": value_or_na(contig_col),
                "gene_start": pd.to_numeric(
                    row[start_col],
                    errors="coerce",
                ),
                "gene_stop": pd.to_numeric(
                    row[stop_col],
                    errors="coerce",
                ),
                "gene_strand": value_or_na(strand_col),
                "gene_annotation": value_or_na(annot_col),
            }
        )

    if not records:
        warnings.append(
            "No CGC membership records found in the gene-level file."
        )

    data = pd.DataFrame(
        records,
        columns=[
            "sample_id",
            "cgc_id",
            "gene_id",
            "gene_type",
            "contig_id",
            "gene_start",
            "gene_stop",
            "gene_strand",
            "gene_annotation",
        ],
    )

    return ParserResult(
        data=data,
        sample_id=sample_id,
        source=file_path,
        parser="dbcan_cgc_membership",
        parser_version=__version__,
        warnings=warnings,
        metadata={
            "tool": "dbCAN",
            "output_type": "cgc_membership",
        },
    )


def _parse_summary(file_path: str, sample_id: Optional[str]) -> ParserResult:
    """Parse the cluster‑level summary."""
    warnings: List[str] = []
    file_path = str(file_path)

    if not Path(file_path).exists():
        raise FileNotFoundError(f"Cluster summary file not found: {file_path}")

    try:
        df = read_table(file_path)
    except Exception as exc:
        raise ValueError(f"Failed to read CGC summary file: {exc}")

    # Canonicalise column names
    df.rename(columns=SUMMARY_COLUMN_MAP, inplace=True)

    # For any remaining columns, make them safe (lowercase, spaces→underscores)
    rename_extra = {
        c: re.sub(r"\s+", "_", c.strip().lower())
        for c in df.columns
        if c not in SUMMARY_COLUMN_MAP.values()
    }
    df.rename(columns=rename_extra, inplace=True)

    if not df.empty:
        missing_required = [c for c in SUMMARY_REQUIRED if c not in df.columns]
        if missing_required:
            raise ValueError(
                f"CGC summary missing required column(s): {missing_required}. "
                f"Present columns: {list(df.columns)}"
            )
        missing_optional = [c for c in SUMMARY_OPTIONAL if c not in df.columns]
        if missing_optional:
            warnings.append(
                f"CGC summary missing optional column(s), omitted from output: {missing_optional}"
            )

    # Coerce numeric columns where present (optional fields only)
    for col in SUMMARY_OPTIONAL:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")

    if sample_id is not None:
        df["sample_id"] = sample_id

    if df.empty:
        warnings.append("CGC summary file is empty.")
        empty_cols = (["sample_id"] if sample_id is not None else []) \
            + list(SUMMARY_REQUIRED) + list(SUMMARY_OPTIONAL)
        empty_df = pd.DataFrame(columns=empty_cols)
        return ParserResult(
            data=empty_df,
            sample_id=sample_id,
            source=file_path,
            parser="dbcan_cgc_summary",
            parser_version=__version__,
            warnings=warnings,
            metadata={"tool": "dbCAN", "output_type": "cgc_summary"},
        )

    return ParserResult(
        data=df,
        sample_id=sample_id,
        source=file_path,
        parser="dbcan_cgc_summary",
        parser_version=__version__,
        warnings=warnings,
        metadata={"tool": "dbCAN", "output_type": "cgc_summary"},
    )


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def main():
    parser = argparse.ArgumentParser(
        description="Parse dbCAN CGC output (gene‑level or summary)."
    )
    parser.add_argument("--input", "-i", required=True, help="Path to CGC output file")
    parser.add_argument(
        "--type", "-t", required=True, choices=["genes", "summary"],
        help="Type of file: 'genes' (cgc_standard_out.tsv) or "
             "'summary' (cgc_standard_out_summary.tsv)",
    )
    parser.add_argument("--sample-id", "-s", default=None, help="Sample identifier")
    args = parser.parse_args()

    result = parse(args.input, args.sample_id, file_type=args.type)
    result.data.to_csv(sys.stdout, sep="\t", index=False)
    if result.warnings:
        for w in result.warnings:
            print(f"# WARNING: {w}", file=sys.stderr)


if __name__ == "__main__":
    main()
