#!/usr/bin/env python3
"""
eggnog.py – ArcheaFlow parser for eggNOG-mapper .emapper.annotations files.

Rewritten to ArcheaFlow Parser Contract v1.0 (see common.py). Notable
correction versus the original parse_eggnog.py:

  * The original skipped every line starting with "#" — which also
    discards eggNOG-mapper's own header line (it starts with
    "#query") — and then read COG category out of a hardcoded
    `cols[6]` (Rule B: positional guessing). eggNOG-mapper's column
    set has changed across versions (an `md5` column was added later;
    KEGG_TC/CAZy/BiGG_Reaction were added in v2), so a fixed index is
    fragile by construction — the original would have silently read
    the wrong field against an older or newer annotations file.
    This version distinguishes the true header line ("#query...",
    single "#") from metadata/footer comment lines ("##...", or a
    trailing "## N queries scanned"-style line) and builds columns
    from the header itself, so it tracks whatever columns this
    particular emapper run actually wrote.
  * Only per-gene COG category counts were returned before. This
    version returns the full per-gene annotation row — Description,
    GOs, EC, KEGG_*, CAZy, PFAMs, etc. — since counting anything is
    engine/builder work, not parsing (Rules E, H). Multi-value cells
    (e.g. comma-joined GO terms) are left exactly as eggNOG-mapper
    wrote them, not split into one row per value — that's a further
    transformation decision for whoever consumes this table.

Usage:
    python eggnog.py --input sample.emapper.annotations --sample-id my_sample
"""

import argparse
import sys
from pathlib import Path
from typing import List, Optional

import pandas as pd
from common import ParserResult, to_snake_case

__version__ = "1.0.0"

REQUIRED_COLUMNS = ["query"]


def parse(input_path: str, sample_id: Optional[str] = None) -> ParserResult:
    """
    Parse an eggNOG-mapper .emapper.annotations file.

    Parameters
    ----------
    input_path : str
        Path to the .emapper.annotations file.
    sample_id : str, optional
        Identifier for the sample; attached to every row.

    Returns
    -------
    ParserResult
        .data has one row per annotated gene/protein, with whatever
        columns this emapper run's own header declared (snake_cased),
        `query` always present.
    """
    warnings: List[str] = []
    file_path = str(input_path)

    if not Path(file_path).exists():
        raise FileNotFoundError(f"eggNOG-mapper annotations file not found: {file_path}")

    with open(file_path) as fh:
        raw_lines = [line.rstrip("\n") for line in fh]

    header_fields: Optional[List[str]] = None
    data_lines: List[str] = []
    for line in raw_lines:
        if not line.strip():
            continue
        if line.startswith("##"):
            continue  # run metadata / footer, e.g. "## 1234 queries scanned"
        if line.startswith("#"):
            if header_fields is None:
                header_fields = line.lstrip("#").split("\t")
            continue
        data_lines.append(line)

    if header_fields is None:
        raise ValueError(
            f"No eggNOG-mapper header line (starting with '#query') found in {file_path}"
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
            f"eggNOG-mapper header is missing expected column(s): {missing_required}. "
            f"Header found: {header_fields}"
        )

    if sample_id is not None:
        data.insert(0, "sample_id", sample_id)

    if data.empty:
        warnings.append("No annotated genes found in eggNOG-mapper output.")

    return ParserResult(
        data=data,
        sample_id=sample_id,
        source=file_path,
        parser="eggnog",
        parser_version=__version__,
        warnings=warnings,
        metadata={"tool": "eggNOG-mapper", "output_type": "annotations"},
    )


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def main():
    parser = argparse.ArgumentParser(
        description="Parse an eggNOG-mapper .emapper.annotations file into canonical format."
    )
    parser.add_argument("--input", "-i", required=True, help="Path to .emapper.annotations")
    parser.add_argument("--sample-id", "-s", default=None, help="Sample identifier")
    args = parser.parse_args()

    result = parse(args.input, args.sample_id)
    result.data.to_csv(sys.stdout, sep="\t", index=False)
    if result.warnings:
        for w in result.warnings:
            print(f"# WARNING: {w}", file=sys.stderr)


if __name__ == "__main__":
    main()
