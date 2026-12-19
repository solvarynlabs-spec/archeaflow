#!/usr/bin/env python3
"""
dbcan_overview.py — ArcheaFlow parser for dbCAN overview files.

Parses dbCAN overview output and returns the canonical ArcheaFlow
per-gene CAZyme/substrate representation.

Parser Contract:
    sample_id
    gene_id
    cazyme_family
    raw_cazyme_hit
    substrate

Only the dbCAN "Recommend Results" field is used as the CAZyme
annotation source. Rows with no recommendation ("-", empty, etc.)
are ignored.

The parser deliberately does not expose dbCAN-specific derived
columns such as cazy_class, family, subfamily, n_tools, etc.
Those are source-format details, not part of the canonical parser
contract.
"""

import argparse
import sys
from pathlib import Path
from typing import List, Optional

import pandas as pd

from common import ParserResult, clean_cazyme_name, find_column, read_table


__version__ = "1.2.0"


#: dbCAN's overview filename by major version. 5.x writes `overview.tsv`
#: (dbcan/constants/base_constants.py::OVERVIEW_FILE); 4.x wrote
#: `overview.txt`. This version-split is parser-owned knowledge (AF-3): a
#: builder accepts whichever spelling the parser names, and a rename or a
#: version difference is fixed here and nowhere else.
NATIVE_FILENAMES = ("overview.tsv", "overview.txt")


# ---------------------------------------------------------------------------
# dbCAN column aliases
# ---------------------------------------------------------------------------

GENE_ID_ALIASES = [
    "gene id",
    "gene_id",
    "query",
    "protein id",
    "protein_id",
    "seq id",
    "seq_id",
    "id",
]

CAZYME_COL_ALIASES = [
    "recommend results",
    "recommend_results",
    "recommended",
    "recommended results",
    "final prediction",
    "prediction",
]

SUBSTRATE_COL_ALIASES = [
    "substrate",
    "substrates",
    "predicted substrate",
    "predicted_substrate",
]


# ---------------------------------------------------------------------------
# Missing / placeholder values
# ---------------------------------------------------------------------------

PLACEHOLDER_VALUES = {
    "",
    "-",
    "#n/a",
    "n/a",
    "na",
    "nan",
    "none",
    "null",
}


# ---------------------------------------------------------------------------
# Parser
# ---------------------------------------------------------------------------

def parse(
    input_path: str,
    sample_id: Optional[str] = None,
) -> ParserResult:
    """
    Parse a dbCAN overview file into the canonical ArcheaFlow schema.

    Parameters
    ----------
    input_path : str
        Path to dbCAN overview.tsv / overview.txt.

    sample_id : str, optional
        Genome/sample identifier attached to every parsed row.

    Returns
    -------
    ParserResult
        Canonical columns:

            sample_id
            gene_id
            cazyme_family
            raw_cazyme_hit
            substrate

        Only rows with a non-placeholder value in "Recommend Results"
        are retained.

        Multi-domain recommendations such as:
            GH13|GT2

        are split into separate records while preserving the raw
        individual token in raw_cazyme_hit.
    """

    warnings: List[str] = []
    file_path = str(input_path)

    # ------------------------------------------------------------------
    # File existence
    # ------------------------------------------------------------------

    if not Path(file_path).exists():
        raise FileNotFoundError(
            f"Overview file not found: {file_path}"
        )

    # ------------------------------------------------------------------
    # Read table
    # ------------------------------------------------------------------

    try:
        df = read_table(file_path)
    except Exception as exc:
        raise ValueError(
            f"Failed to read overview file: {exc}"
        ) from exc

    # ------------------------------------------------------------------
    # Resolve required columns
    # ------------------------------------------------------------------

    gene_col = find_column(df, GENE_ID_ALIASES)

    if gene_col is None:
        raise ValueError(
            "No gene/protein ID column found. "
            f"Looked for {GENE_ID_ALIASES}. "
            f"Available columns: {list(df.columns)}"
        )

    cazyme_col = find_column(df, CAZYME_COL_ALIASES)

    if cazyme_col is None:
        raise ValueError(
            "No dbCAN recommendation column found. "
            f"Looked for {CAZYME_COL_ALIASES}. "
            f"Available columns: {list(df.columns)}"
        )

    # Substrate is optional because real dbCAN 5.1.2 output may not
    # contain the substrate column.
    substrate_col = find_column(
        df,
        SUBSTRATE_COL_ALIASES,
    )

    if substrate_col is None:
        warnings.append(
            "No substrate column found; substrate field will be empty."
        )

    # ------------------------------------------------------------------
    # Parse records
    # ------------------------------------------------------------------

    records = []

    for _, row in df.iterrows():

        gene_id = str(row[gene_col]).strip()
        cazyme_raw = str(row[cazyme_col]).strip()

        if not gene_id:
            continue

        # --------------------------------------------------------------
        # IMPORTANT:
        # Only "Recommend Results" is accepted.
        #
        # Example:
        #   1_1 -> GH13 -> keep
        #   1_2 -> CBM50 -> keep
        #   1_3 -> "-" -> discard
        # --------------------------------------------------------------

        if cazyme_raw.casefold() in PLACEHOLDER_VALUES:
            continue

        # --------------------------------------------------------------
        # Optional substrate
        # --------------------------------------------------------------

        if substrate_col is not None:
            substrate_raw = str(row[substrate_col]).strip()

            if substrate_raw.casefold() in PLACEHOLDER_VALUES:
                substrate = ""
            else:
                substrate = substrate_raw
        else:
            substrate = ""

        # --------------------------------------------------------------
        # dbCAN may represent multiple CAZyme domains in one field.
        # Preserve each individual raw token.
        # --------------------------------------------------------------

        domains = cazyme_raw.split("|")

        for domain in domains:

            raw_hit = domain.strip()

            if raw_hit.casefold() in PLACEHOLDER_VALUES:
                continue

            cleaned = clean_cazyme_name(raw_hit)

            if cleaned.casefold() in PLACEHOLDER_VALUES:
                continue

            records.append(
                {
                    "sample_id": sample_id,
                    "gene_id": gene_id,
                    "cazyme_family": cleaned,
                    "raw_cazyme_hit": raw_hit,
                    "substrate": substrate,
                }
            )

    # ------------------------------------------------------------------
    # ALWAYS return the frozen canonical schema.
    #
    # This is important even when the input contains zero CAZyme hits.
    # ------------------------------------------------------------------

    canonical_columns = [
        "sample_id",
        "gene_id",
        "cazyme_family",
        "raw_cazyme_hit",
        "substrate",
    ]

    data = pd.DataFrame(
        records,
        columns=canonical_columns,
    )

    if data.empty:
        warnings.append(
            "No CAZyme hits detected in the overview file."
        )

    return ParserResult(
        data=data,
        sample_id=sample_id,
        source=file_path,
        parser="dbcan_overview",
        parser_version=__version__,
        warnings=warnings,
        metadata={
            "tool": "dbCAN",
            "output_type": "overview",
        },
    )


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(
        description=(
            "Parse dbCAN overview.tsv into the canonical "
            "ArcheaFlow CAZyme annotation table."
        )
    )

    parser.add_argument(
        "--input",
        "-i",
        required=True,
        help="Path to dbCAN overview.tsv / overview.txt",
    )

    parser.add_argument(
        "--sample-id",
        "-s",
        default=None,
        help="Sample/genome identifier",
    )

    args = parser.parse_args()

    result = parse(
        args.input,
        args.sample_id,
    )

    result.data.to_csv(
        sys.stdout,
        sep="\t",
        index=False,
    )

    if result.warnings:
        for warning in result.warnings:
            print(
                f"# WARNING: {warning}",
                file=sys.stderr,
            )


if __name__ == "__main__":
    main()
