#!/usr/bin/env python3
"""
build_sulfatase_matrix.py — builds genome x SulfAtlas count matrices.

Pivots the canonical SULFATASE table (docs/DATA_CONTRACTS.md, "SULFATASE") into
the genome x feature matrices the analysis layer consumes.

Each output carries a provenance header line recording its level and kind, so a
file can never be read without knowing what its columns mean:

    # archeaflow sulfatase count matrix; level=sulfatase_subfamily_token


Levels
------
    sulfatase_subfamily_token   DEFAULT. Columns are full SulfAtlas tokens —
                                S1_8, S1_15, S3. Cross-genome comparable.
    sulfatase_family            Columns are families — S1, S3, S4.

**Never pivot on `sulfatase_subfamily`.** That column holds the bare subfamily
number, and a subfamily number is meaningful only within its family: an `8`
from S1 and an `8` from S3 are unrelated enzymes that would be summed into one
column. The bare number is descriptive only; the token is the feature. This is
the C-INST rule — a within-parent label is not a cross-genome feature — and the
level is deliberately not offered here.


The aggregation invariant
-------------------------
    family_count[f] == sum of subfamily_count[s] for every s under f    (C-AGG)

This holds exactly, and is asserted by `check_aggregation()` below rather than
assumed. Two design choices make it true:

1. Bare family hits (a `S3` with no subfamily) get `S3` as their subfamily-level
   token, so they appear in BOTH matrices rather than being dropped from the
   subfamily one.
2. Both matrices are pivoted from the same table in the same call, over the
   same genome universe.

An earlier version dropped subfamily-less rows from the subfamily matrix only.
On sample4 that produced a family total of 92 against a subfamily total of 89 —
two canonical artifacts from one table disagreeing by construction.


Cell values
-----------
Counts of evidence rows: how many sulfatase hits of that feature in that
genome. Derive presence/absence with --presence-absence-output, or with
`(matrix > 0).astype(int)`.

Note that a count is hits, NOT distinct proteins: one protein matching several
SulfAtlas entries contributes several rows. Use the target_id column of
sulfatase_table.tsv if distinct proteins are what an analysis needs.


Input
-----
--from-table pivots an existing canonical sulfatase_table.tsv. Prefer it: it is
cheap, and an analyst holding only the shipped canonical tables can rebuild
every matrix without the dbCAN output tree.

--dbcan-dir re-derives the row-level table first, so the pipeline can produce
table and matrices from one invocation over the same run.


Usage
-----
    build_sulfatase_matrix.py --from-table canonical/sulfatase_table.tsv \\
        --output canonical/sulfatase_matrix.tsv \\
        --presence-absence-output canonical/sulfatase_presence_absence.tsv \\
        --family-output canonical/sulfatase_family_matrix.tsv \\
        --family-presence-absence-output canonical/sulfatase_family_presence_absence.tsv
"""

import argparse
import sys
from typing import Dict, List, Optional

import pandas as pd

from builder_common import derive_sulfatase_table, load_id_manifest, write_canonical


SUBFAMILY_LEVEL = "sulfatase_subfamily_token"
FAMILY_LEVEL = "sulfatase_family"
VALID_LEVELS = (SUBFAMILY_LEVEL, FAMILY_LEVEL)

# Cells carrying no usable value. The table writes pd.NA, which survives a
# round trip through TSV as an empty string or the literal "NA", so all three
# forms must be treated alike.
MISSING_VALUES = frozenset({"", "NA", "nan", "None", "<NA>"})


def is_missing(value) -> bool:
    """True when a cell carries no usable value, in any of its several forms."""
    if value is None:
        return True
    if isinstance(value, float) and pd.isna(value):
        return True
    try:
        if pd.isna(value):
            return True
    except (TypeError, ValueError):
        pass
    return str(value).strip() in MISSING_VALUES


def load_table(dbcan_dir: Optional[str],
               from_table: Optional[str],
               id_manifest: Optional[Dict[str, str]]) -> pd.DataFrame:
    """Obtain the row-level SULFATASE table from whichever source was requested."""
    if (dbcan_dir is None) == (from_table is None):
        raise ValueError("Provide exactly one of --dbcan-dir or --from-table.")

    if from_table is not None:
        table = pd.read_csv(from_table, sep="\t", dtype=str,
                            keep_default_na=False, comment="#")
        # A shipped table cannot tell us about genomes with zero hits; the best
        # available universe is the genomes that do appear.
        table.attrs["genomes_seen"] = sorted(set(table["genome_id"]))
        return table

    return derive_sulfatase_table(dbcan_dir, id_manifest=id_manifest)


def genome_universe(table: pd.DataFrame) -> List[str]:
    """
    Every genome that was analysed, including those with zero hits.

    A genome missing from the matrix is indistinguishable from one that was
    never analysed (AF-6), so the universe comes from what the builder SAW, not
    from what produced rows.
    """
    seen = table.attrs.get("genomes_seen")
    if seen:
        return sorted(set(seen) | set(table["genome_id"]))
    return sorted(set(table["genome_id"]))


def build_level(table: pd.DataFrame, level: str) -> pd.DataFrame:
    """Pivot the table into a genome x feature count matrix at one level."""
    if level not in VALID_LEVELS:
        raise ValueError(f"level must be one of {VALID_LEVELS}, got {level!r}")

    if level not in table.columns:
        raise ValueError(
            f"sulfatase_table is missing the {level!r} column. A table built "
            f"before this revision has no subfamily token; rebuild it with the "
            f"current build_sulfatase_table.py."
        )

    universe = genome_universe(table)

    resolvable = table[~table[level].map(is_missing)]
    unresolvable = len(table) - len(resolvable)
    if unresolvable:
        print(f"# NOTE: {unresolvable} of {len(table)} SULFATASE rows had no "
              f"resolvable {level!r} value and were excluded from the matrix "
              f"(retained in sulfatase_table.tsv).", file=sys.stderr)

    if resolvable.empty:
        # Every genome still gets a row; there are simply no feature columns.
        return pd.DataFrame({"genome_id": universe})

    matrix = resolvable.groupby(["genome_id", level]).size().unstack(fill_value=0)
    matrix = matrix.reindex(index=universe, fill_value=0)
    matrix.index.name = "genome_id"

    # Deterministic column order — a matrix that reorders between runs is not
    # byte-comparable, and byte comparison is how non-regression is checked.
    matrix = matrix[sorted(matrix.columns)]

    return matrix.reset_index()


def check_aggregation(table: pd.DataFrame,
                      subfamily_matrix: pd.DataFrame,
                      family_matrix: pd.DataFrame) -> None:
    """
    Assert C-AGG: each family count equals the sum of its subfamily counts.

    Checked rather than assumed, because the two matrices are built by separate
    groupby operations and a change to either could silently break the
    relationship. Raises with the offending genome and family.
    """
    if FAMILY_LEVEL not in table.columns or SUBFAMILY_LEVEL not in table.columns:
        return

    # Which subfamily tokens belong to which family, taken from the table
    # rather than from string prefixes — a token like "S1_4.1.1" must not be
    # matched by naive prefix logic.
    members: Dict[str, set] = {}
    for _, row in table.iterrows():
        family = row[FAMILY_LEVEL]
        token = row[SUBFAMILY_LEVEL]
        if is_missing(family) or is_missing(token):
            continue
        members.setdefault(str(family), set()).add(str(token))

    subfamily_indexed = subfamily_matrix.set_index("genome_id")
    family_indexed = family_matrix.set_index("genome_id")

    for genome in family_indexed.index:
        for family in family_indexed.columns:
            declared = int(family_indexed.loc[genome, family])
            tokens = [t for t in members.get(str(family), set())
                      if t in subfamily_indexed.columns]
            summed = int(sum(subfamily_indexed.loc[genome, t] for t in tokens))
            if declared != summed:
                raise ValueError(
                    f"C-AGG violated for {genome} / {family}: family matrix says "
                    f"{declared}, subfamily tokens {sorted(tokens)} sum to {summed}. "
                    f"The two matrices disagree about the same evidence."
                )


def build_presence_absence(matrix: pd.DataFrame) -> pd.DataFrame:
    """
    Derive an integer 0/1 presence/absence matrix from a count matrix.

    Contract (docs/DATA_CONTRACTS.md, C-PA):
        P/A[i,j] = 1 if COUNT[i,j] > 0, else 0

    Row universe, feature universe and column ordering are preserved exactly.
    """
    if "genome_id" not in matrix.columns:
        raise ValueError("count matrix must contain a 'genome_id' column")

    result = matrix.copy()
    for column in result.columns:
        if column == "genome_id":
            continue
        result[column] = (result[column] > 0).astype(int)

    return result


def write_with_provenance(matrix: pd.DataFrame, path: str,
                          level: str, kind: str) -> None:
    """Write a matrix with a leading comment recording its level and kind."""
    write_canonical(matrix, path, sort_by=["genome_id"], stamp_run_id=False)

    with open(path, "r") as handle:
        body = handle.read()
    with open(path, "w") as handle:
        handle.write(f"# archeaflow sulfatase {kind} matrix; level={level}\n")
        handle.write(body)


def build(dbcan_dir: Optional[str] = None,
          level: str = SUBFAMILY_LEVEL,
          id_manifest: Optional[Dict[str, str]] = None,
          from_table: Optional[str] = None) -> pd.DataFrame:
    """Build one count matrix. Kept for callers that want a single level."""
    table = load_table(dbcan_dir, from_table, id_manifest)
    return build_level(table, level)


def main():
    ap = argparse.ArgumentParser(
        description="Build genome x SulfAtlas count matrices."
    )
    source = ap.add_mutually_exclusive_group(required=True)
    source.add_argument("--from-table",
                        help="Path to an existing canonical sulfatase_table.tsv. Preferred.")
    source.add_argument("--dbcan-dir",
                        help="Directory of per-genome dbCAN output; re-derives the "
                             "row-level table first.")
    ap.add_argument("--level", default=SUBFAMILY_LEVEL, choices=list(VALID_LEVELS),
                    help="Level for --output. Default: sulfatase_subfamily_token.")
    ap.add_argument("--id-manifest", default=None,
                    help="TSV of genome_id<TAB>staged_filename. When given, genome "
                         "identity comes from workflow metadata rather than filenames.")
    ap.add_argument("--output", "-o", default=None)
    ap.add_argument("--presence-absence-output", default=None,
                    help="Path for the 0/1 matrix derived from --output's counts.")
    ap.add_argument("--family-output", default=None,
                    help="Path for the family-level count matrix.")
    ap.add_argument("--family-presence-absence-output", default=None,
                    help="Path for the 0/1 matrix derived from family counts.")
    args = ap.parse_args()

    table = load_table(
        args.dbcan_dir,
        args.from_table,
        load_id_manifest(args.id_manifest) if args.id_manifest else None,
    )

    matrix = build_level(table, args.level)

    wants_family = args.family_output or args.family_presence_absence_output
    family_matrix = build_level(table, FAMILY_LEVEL) if wants_family else None

    # Whenever both levels exist, the aggregation invariant is checked before
    # anything is written. A violation is a defect in this builder, not a
    # warning for the reader to weigh.
    if family_matrix is not None and args.level == SUBFAMILY_LEVEL:
        check_aggregation(table, matrix, family_matrix)

    if args.output:
        write_with_provenance(matrix, args.output, args.level, "count")

    if args.presence_absence_output:
        write_with_provenance(build_presence_absence(matrix),
                              args.presence_absence_output,
                              args.level, "presence-absence")

    if args.family_output:
        write_with_provenance(family_matrix, args.family_output,
                              FAMILY_LEVEL, "count")

    if args.family_presence_absence_output:
        write_with_provenance(build_presence_absence(family_matrix),
                              args.family_presence_absence_output,
                              FAMILY_LEVEL, "presence-absence")

    if not any([args.output, args.presence_absence_output,
                args.family_output, args.family_presence_absence_output]):
        print(f"# archeaflow sulfatase count matrix; level={args.level}")
        matrix.sort_values("genome_id").to_csv(sys.stdout, sep="\t", index=False)


if __name__ == "__main__":
    main()