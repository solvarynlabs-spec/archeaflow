#!/usr/bin/env python3
"""
gtdbtk.py – ArcheaFlow parser for GTDB-Tk <prefix>.{bac120,ar53}.summary.tsv.

Rewritten to ArcheaFlow Parser Contract v1.0 (see common.py). Notable
correction versus the original parse_gtdbtk.py:

  * GTDB-Tk's real summary.tsv has ~19 columns (classification,
    fastani_reference/_radius/_taxonomy/_ani/_af, closest_placement_*,
    pplacer_taxonomy, classification_method, note,
    other_related_references(...), msa_percent, translation_table,
    red_value, warnings). The original cherry-picked 4 of them
    (classification, fastani_reference, fastani_ani, fastani_af) plus
    a mislabeled "closest_placement" (it read
    closest_placement_reference but named the output field as if it
    were the taxonomy). Everything else — RED value, MSA coverage,
    classification method, warnings, the full ANI/AF radius, and the
    list of other related references — was silently dropped. This
    version preserves the full row (Rule E); genuinely unrecognised
    or renamed columns (this has happened between GTDB-Tk versions —
    e.g. aa_percent vs msa_percent, closest_genome_reference vs
    fastani_reference) fall through under a snake_case name rather
    than being lost.
  * `user_genome` (GTDB-Tk's own row identifier) is kept as
    `assembly_name`, separate from an optional `sample_id` override,
    same convention as the quast/checkm2 parsers.

v1.1.0: `classification` is now also split into seven canonical rank
columns (domain, phylum, class, order, family, genus, species) per
docs/ARCHITECTURE.md section 7 ("split classification into rank
columns"). This was the one section-7 requirement the v1.0.0 parser
didn't yet meet — everything else (full-row preservation, provenance,
warnings, no reinterpretation of GTDB-Tk's own calls) was already
correct and is unchanged. The original `classification` string is
still emitted unmodified (Rule F / section 7 "preserve original
classification") — the rank columns are a derived, side-by-side view,
not a replacement. Splitting is purely syntactic (splitting on the
'rank__' prefixes GTDB-Tk itself writes); it does not reinterpret,
validate, or correct the classification GTDB-Tk assigned.

Usage:
    python gtdbtk.py --input gtdbtk.bac120.summary.tsv --sample-id my_sample
"""

import argparse
import sys
from pathlib import Path
from typing import Dict, List, Optional

import pandas as pd
from common import ParserResult, find_column, read_table, to_snake_case

__version__ = "1.1.0"

USER_GENOME_ALIASES = ["user_genome"]

# GTDB taxonomy string ranks, in order, as GTDB-Tk itself writes them:
# "d__Archaea;p__Halobacterota;c__Halobacteria;o__...;f__...;g__...;s__..."
# This is GTDB-Tk's own native output convention, not an ArcheaFlow
# invention — see https://gtdb.ecogenomic.org/faq for the prefix scheme.
GTDB_RANKS: List[str] = ["domain", "phylum", "class", "order", "family", "genus", "species"]
GTDB_RANK_PREFIXES: Dict[str, str] = {
    "domain": "d__", "phylum": "p__", "class": "c__", "order": "o__",
    "family": "f__", "genus": "g__", "species": "s__",
}

# GTDB-Tk 2.x column names (docs.ecogenomics.github.io/GTDBTk), with a
# few known cross-version alternates aliased alongside them.
COLUMN_ALIASES: Dict[str, List[str]] = {
    "classification":                  ["classification"],
    "fastani_reference":               ["fastani_reference", "closest_genome_reference"],
    "fastani_reference_radius":        ["fastani_reference_radius", "closest_genome_reference_radius"],
    "fastani_taxonomy":                ["fastani_taxonomy", "closest_genome_taxonomy"],
    "fastani_ani":                     ["fastani_ani", "closest_genome_ani"],
    "fastani_af":                      ["fastani_af", "closest_genome_af"],
    "closest_placement_reference":     ["closest_placement_reference"],
    "closest_placement_radius":        ["closest_placement_radius"],
    "closest_placement_taxonomy":      ["closest_placement_taxonomy"],
    "closest_placement_ani":           ["closest_placement_ani"],
    "closest_placement_af":            ["closest_placement_af"],
    "pplacer_taxonomy":                ["pplacer_taxonomy"],
    "classification_method":           ["classification_method"],
    "note":                            ["note"],
    "other_related_references":        ["other_related_references(genome_id,species_name,radius,ANI,AF)"],
    "msa_percent":                     ["msa_percent", "aa_percent"],
    "translation_table":               ["translation_table"],
    "red_value":                       ["red_value"],
    "warnings":                        ["warnings"],
}

def _split_gtdb_classification(classification) -> Dict[str, Optional[str]]:
    """
    Split a GTDB 'd__X;p__Y;...;s__Z' string into a {rank: value} dict.

    A rank whose token is present but empty after the prefix (e.g. a
    trailing "s__" with no species name — the normal way GTDB-Tk marks
    "not resolved to species") maps to None, same as a rank that's
    missing from the string entirely. Rule G: this function never
    raises on a malformed string — it returns None for every rank it
    can't confidently extract, so one bad row never drops the parse.
    """
    result: Dict[str, Optional[str]] = {rank: None for rank in GTDB_RANKS}
    if not isinstance(classification, str) or not classification.strip():
        return result
    for token in classification.split(";"):
        token = token.strip()
        for rank, prefix in GTDB_RANK_PREFIXES.items():
            if token.startswith(prefix):
                value = token[len(prefix):].strip()
                result[rank] = value if value else None
    return result


def _looks_like_gtdb_classification(classification) -> bool:
    """True if *classification* contains at least one recognised 'rank__' token."""
    if not isinstance(classification, str) or not classification.strip():
        return False
    return any(prefix in classification for prefix in GTDB_RANK_PREFIXES.values())


REQUIRED_COLUMNS = ["classification"]
NUMERIC_COLUMNS = [
    "fastani_reference_radius", "fastani_ani", "fastani_af",
    "closest_placement_radius", "closest_placement_ani", "closest_placement_af",
    "msa_percent", "translation_table", "red_value",
]


def parse(input_path: str, sample_id: Optional[str] = None) -> ParserResult:
    """
    Parse a GTDB-Tk summary.tsv (bac120 or ar53).

    Parameters
    ----------
    input_path : str
        Path to gtdbtk.{bac120,ar53}.summary.tsv.
    sample_id : str, optional
        Sample identifier override — only applied when the summary has
        exactly one row (same convention as quast/checkm2).

    Returns
    -------
    ParserResult
        .data has one row per genome, `classification` always present,
        every other GTDB-Tk column preserved under a canonical or
        snake_case pass-through name.
    """
    warnings: List[str] = []
    file_path = str(input_path)

    if not Path(file_path).exists():
        raise FileNotFoundError(f"GTDB-Tk summary not found: {file_path}")

    try:
        df = read_table(file_path)
    except Exception as exc:
        raise ValueError(f"Failed to read GTDB-Tk summary: {exc}")

    if df.empty:
        warnings.append("GTDB-Tk summary file is empty (no genomes classified).")
        empty_cols = (["sample_id"] if sample_id is not None else []) \
            + ["assembly_name"] + list(COLUMN_ALIASES.keys()) + GTDB_RANKS
        return ParserResult(
            data=pd.DataFrame(columns=empty_cols),
            sample_id=sample_id,
            source=file_path,
            parser="gtdbtk",
            parser_version=__version__,
            warnings=warnings,
            metadata={"tool": "GTDB-Tk", "output_type": "summary"},
        )

    user_genome_col = find_column(df, USER_GENOME_ALIASES)
    if user_genome_col is None:
        raise ValueError(
            f"No 'user_genome' column found in GTDB-Tk summary. Columns: {list(df.columns)}"
        )

    rename_map: Dict[str, str] = {}
    for canonical, aliases in COLUMN_ALIASES.items():
        found = find_column(df, aliases)
        if found:
            rename_map[found] = canonical
    df = df.rename(columns={user_genome_col: "assembly_name", **rename_map})

    known = {"assembly_name", *COLUMN_ALIASES.keys()}
    leftover_rename = {c: to_snake_case(c) for c in df.columns if c not in known}
    df = df.rename(columns=leftover_rename)

    missing_required = [c for c in REQUIRED_COLUMNS if c not in df.columns]
    if missing_required:
        raise ValueError(
            f"GTDB-Tk summary missing required column(s): {missing_required}. "
            f"Present columns: {list(df.columns)}"
        )

    missing_optional = [c for c in COLUMN_ALIASES if c not in df.columns and c not in REQUIRED_COLUMNS]
    if missing_optional:
        warnings.append(
            f"GTDB-Tk summary missing optional column(s), omitted from output: {missing_optional}"
        )

    for col in NUMERIC_COLUMNS:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")

    if sample_id is not None:
        if len(df) == 1:
            df.insert(0, "sample_id", sample_id)
            if df.loc[0, "assembly_name"] != sample_id:
                warnings.append(
                    f"sample_id override '{sample_id}' differs from GTDB-Tk's "
                    f"user_genome '{df.loc[0, 'assembly_name']}' — both are kept "
                    f"(sample_id, assembly_name)."
                )
        else:
            warnings.append(
                f"sample_id override '{sample_id}' ignored: summary has "
                f"{len(df)} rows, so it can't apply to a single genome. "
                "Using the native user_genome column per row instead."
            )
            df.insert(0, "sample_id", df["assembly_name"])
    else:
        df.insert(0, "sample_id", df["assembly_name"])

    # Split `classification` into the seven canonical rank columns
    # (section 7 / section 10.4 TaxonomyRecord). Purely syntactic: split
    # on GTDB-Tk's own 'rank__' prefixes, no reinterpretation of the
    # classification itself. A rank absent from the string (e.g. an
    # unresolved species call, "s__") becomes pd.NA, not a fabricated
    # value or a dropped row.
    rank_cols = df["classification"].apply(_split_gtdb_classification)
    for rank in GTDB_RANKS:
        df[rank] = rank_cols.apply(lambda d: d[rank])

    unparsed = int((~df["classification"].apply(_looks_like_gtdb_classification)).sum())
    if unparsed:
        warnings.append(
            f"{unparsed} row(s) had a `classification` value that doesn't match "
            "GTDB-Tk's 'd__...;p__...;...;s__...' format — rank columns for "
            "those rows are left as missing (NA) rather than guessed; the raw "
            "`classification` value is preserved unchanged."
        )

    return ParserResult(
        data=df,
        sample_id=sample_id,
        source=file_path,
        parser="gtdbtk",
        parser_version=__version__,
        warnings=warnings,
        metadata={"tool": "GTDB-Tk", "output_type": "summary"},
    )


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def main():
    parser = argparse.ArgumentParser(
        description="Parse a GTDB-Tk summary.tsv into canonical format."
    )
    parser.add_argument("--input", "-i", required=True, help="Path to gtdbtk summary.tsv")
    parser.add_argument("--sample-id", "-s", default=None, help="Sample identifier")
    args = parser.parse_args()

    result = parse(args.input, args.sample_id)
    result.data.to_csv(sys.stdout, sep="\t", index=False)
    if result.warnings:
        for w in result.warnings:
            print(f"# WARNING: {w}", file=sys.stderr)


if __name__ == "__main__":
    main()
