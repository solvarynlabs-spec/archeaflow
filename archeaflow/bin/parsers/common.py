#!/usr/bin/env python3
"""
common.py — Shared utilities for ArcheaFlow parsers.

This is the ONLY shared module in bin/parsers/. Per the frozen parser
contract, we deliberately do not split this further into
parser_base.py / schema.py / normalizer.py / validator.py / etc. — a
handful of small, mostly-independent parsers do not need that much
machinery. If a genuine second shared concern shows up later, prefer
adding one well-named function here over adding a new file.

ArcheaFlow Parser Contract v1.0
--------------------------------
Every parser in this directory:

  A. exposes a `parse(input_path, sample_id=None, ...) -> ParserResult`
     function as its public interface (CLI is a thin wrapper around it).
  B. never guesses a semantic column positionally (`df.columns[0]`,
     `cols[6]`, ...) when the source format has named/aliasable headers.
     Positional access is only acceptable for formats that are
     genuinely headerless by specification (e.g. raw InterProScan TSV);
     even then, the field list is a named constant, not a bare index.
  C. resolves column name variation across tool versions through an
     explicit COLUMN_ALIASES mapping, not fuzzy/implicit matching.
  D. distinguishes REQUIRED_COLUMNS (parse fails with a clear error if
     absent) from OPTIONAL_COLUMNS (included when present, silently
     omitted — never fabricated — when not).
  E. never silently drops biological information. Prefer returning the
     full native record set over a pre-filtered "top hit" or summary
     count; let engine/builder layers decide what to aggregate.
  F. preserves raw source values alongside any normalized
     representation when normalization is lossy or opinionated
     (e.g. `raw_hit` next to a cleaned `annotation_hit`).
  G. returns the same canonical schema whether or not any rows were
     parsed — an empty result is an empty DataFrame with the right
     columns, not a different shape.
  H. never builds biological matrices (presence/absence, distance,
     one-hot) — that is builder-layer work.
  I. never performs downstream statistics or derived scoring (e.g. a
     composite "quality score") — that is engine-layer work. A parser
     reports exactly what the tool wrote.
  J. always sets `metadata["tool"]` (and `output_type` where a tool has
     more than one output shape) so provenance is traceable from the
     ParserResult alone.
"""

from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional

import pandas as pd


@dataclass
class ParserResult:
    """
    Canonical result container returned by every ArcheaFlow parser.

    Attributes
    ----------
    data : pd.DataFrame
        Parsed, normalized data. Columns are canonical. May be empty
        (but always has the correct schema).
    sample_id : str or None
        Sample identifier, if known.
    source : str
        Path to the original file that was parsed.
    parser : str
        Name of the parser (e.g. "dbcan_overview").
    parser_version : str
        Version string of the parser.
    warnings : list[str]
        Non‑fatal messages about unusual or missing content.
    metadata : dict
        Additional information (tool name, output type, etc.).
    """
    data: pd.DataFrame
    sample_id: Optional[str] = None
    source: str = ""
    parser: str = ""
    parser_version: str = ""
    warnings: List[str] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)


def find_column(df: pd.DataFrame, aliases: List[str]) -> Optional[str]:
    """
    Locate a column whose case‑folded name matches one of the *aliases*.
    Returns the actual column name, or None if no match is found.
    """
    normalised = {col.casefold(): col for col in df.columns}
    for alias in aliases:
        key = alias.casefold()
        if key in normalised:
            return normalised[key]
    return None


def resolve_aliases(
    df: pd.DataFrame,
    column_aliases: Dict[str, List[str]],
) -> Dict[str, str]:
    """
    Given a {canonical_name: [alias, ...]} mapping, find which aliases
    are actually present in *df* and return a rename map suitable for
    `df.rename(columns=rename_map)` — {found_column: canonical_name}.

    Canonical names with no match in *df* are simply absent from the
    returned map (see `require_columns` to enforce required ones).
    """
    rename_map: Dict[str, str] = {}
    for canonical, aliases in column_aliases.items():
        found = find_column(df, aliases)
        if found:
            rename_map[found] = canonical
    return rename_map


def require_columns(
    df: pd.DataFrame,
    required: Iterable[str],
    context: str = "",
) -> None:
    """
    Raise a clear ValueError if any of *required* canonical column
    names are missing from *df* (call this AFTER renaming to canonical
    names via resolve_aliases, so it checks canonical names, not raw
    source headers).
    """
    missing = [c for c in required if c not in df.columns]
    if missing:
        where = f" ({context})" if context else ""
        raise ValueError(
            f"Missing required column(s){where}: {missing}. "
            f"Present columns: {list(df.columns)}"
        )


def read_table(path: str, fallback_whitespace: bool = True) -> pd.DataFrame:
    """
    Read a text table from *path*.

    Tries tab‑separated first (common in bioinformatics tools).
    If that fails and *fallback_whitespace* is True, attempts generic
    whitespace separation.  Column names are stripped.
    Raises ValueError if the file cannot be parsed as a table with >1 column.
    """
    for sep, desc in [("\t", "tab"), (r"\s+", "whitespace")]:
        if sep == r"\s+" and not fallback_whitespace:
            break
        try:
            df = pd.read_csv(
                path,
                sep=sep,
                engine="python",
                dtype=str,
                na_values=["", "NA", "N/A", "#N/A"],
                keep_default_na=False,
            )
            if df.shape[1] > 1:
                df.columns = [str(c).strip() for c in df.columns]
                return df
        except Exception:
            pass
    raise ValueError(f"Could not read file as table: {path}")


def clean_cazyme_name(raw: str) -> str:
    """
    Remove parenthetical ranges (e.g. "(1-3)") and extra whitespace from
    a CAZyme family name.  This is a purely cosmetic normalisation;
    subfamily suffixes and case are **never** collapsed — case in
    particular is left exactly as dbCAN wrote it, since CAZy family
    identifiers have not been established as case-insensitive.

    This function removes only formatting artefacts known to originate
    from the dbCAN output representation.
    """
    import re
    cleaned = str(raw).strip()
    # remove ranges like (1-3) or (1–3)
    cleaned = re.sub(r"\(\d+[-\u2013]\d+\)", "", cleaned).strip()
    return cleaned


def to_snake_case(name: str) -> str:
    """
    Best-effort conversion of an arbitrary source column header into a
    snake_case identifier, for pass-through columns that don't have an
    explicit canonical alias (e.g. GTDB-Tk's less common columns).
    Only used for columns where an explicit COLUMN_ALIASES entry isn't
    worth maintaining — anything semantically important should have a
    named alias entry instead of relying on this.
    """
    import re
    s = str(name).strip()
    s = re.sub(r"[^\w]+", "_", s)
    s = re.sub(r"_+", "_", s).strip("_")
    return s.lower()


def numeric_or_na(series: "pd.Series") -> "pd.Series":
    """Coerce a Series to numeric, turning unparseable values into NaN
    rather than raising — used for optional numeric fields where the
    tool sometimes writes placeholders like 'N/A'."""
    return pd.to_numeric(series, errors="coerce")
