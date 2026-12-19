#!/usr/bin/env python3
"""
build_cazyme_matrix.py — builds a genome x CAZy-feature count matrix.

Pivots the canonical CAZYME table (docs/DATA_CONTRACTS.md, "CAZYME") into the
genome x feature matrices the analysis layer consumes.

A matrix produced here is defined by three choices, and all three are recorded
in the output's header line so a file can never be read without them:

    tier   which evidence is counted     consensus | resolved | all
    level  what a column is              cazy_subfamily | base_family |
                                         cazyme_family | cazy_class
    kind   what a cell is                count | presence-absence


Cell values
-----------
Cells are COUNTS OF OBSERVATIONS — rows in cazyme_table.tsv, one per
(gene, base CAZy family). Counts rather than presence/absence, so nothing is
discarded; derive presence/absence with --presence-absence-output or with
`(matrix > 0).astype(int)`, rather than this script picking one.

What a count means depends on --level, and the difference is not cosmetic:

    --level cazy_subfamily  DEFAULT, and the level the canonical table stores.
                            Official CAZy subfamilies kept (GH13_49), eCAMI
                            clusters stripped (GT4_e2133 -> GT4). The finest
                            scientifically valid resolution; see below.

    --level base_family     Columns are CAZy families — GH13, GT4, CBM5.
                            DERIVED from cazy_subfamily by aggregation, and
                            the level at which the three dbCAN tools are
                            unified (GT81 and GT81_e16 are the same claim).

    --level cazyme_family   Columns keep the raw eCAMI suffix — GT4_e1175.
                            Diagnostic only: the columns do NOT compare across
                            genomes, because a dbCAN-sub cluster in one genome
                            has no guaranteed correspondence to one in
                            another.

    --level cazy_class      Columns are GH / GT / PL / CE / AA / CBM. The count
                            is OBSERVATIONS, NOT genes: a gene carrying two
                            families of the same class is counted twice.
                            Measured on sample4, three genes do this —
                            NC_013922.1_3365 carries both GH109 and GH179 and
                            contributes 2 to the GH column.


Why cazy_subfamily is the default
---------------------------------
The rule is an asymmetry: **subfamily aggregates to family; family cannot
recover subfamily.** So the canonical artifact stores the finest
scientifically valid resolution and coarser views are derived from it.

Two suffixes, two different answers:

    GH13_49     an official CAZy subfamily. Curated, stable across releases,
                and created precisely BECAUSE family level is functionally
                ambiguous — GH13 spans alpha-amylase, pullulanase and
                cyclodextrin glucanotransferase. Collapsing them asserts those
                enzymes are interchangeable. KEPT.

    GT4_e2133   a dbCAN-sub eCAMI cluster. Not curated, not stable across
                dbCAN releases, and a cluster in one genome has no guaranteed
                correspondence to one in another. STRIPPED.

`base_family` remains the correct **union key** in build_cazyme_table.py: it is
the level at which DIAMOND, HMMER and dbCAN-sub make the same claim, so GT81
and GT81_e16 must unify there. It is not the correct storage level, and this
builder aggregates to it on request rather than the table storing it alone.

This matches bin/parsers/dbcan_cgc.py, so the CAZyme and CGC layers describe
the same enzymes at the same resolution, and mirrors the sulfatase layer, where
S1_8 is stored and S1 is derived with C-AGG asserted.

Measured on sample4, resolved tier: 47 distinct cazyme_family tokens, 33
cazy_subfamily, 30 base_family. The 3-column difference is four GH13
subfamilies and GH130_3.


Why not cazyme_family
---------------------
`cazyme_family` carries dbCAN-sub's eCAMI cluster suffix, and an eCAMI cluster
is NOT a CAZy subfamily — it is a clustering artifact of dbCAN-sub's own
database. Pivoting on it shatters a family across columns that no longer
correspond between genomes.

Measured on the five-genome reference run, resolved tier:

    distinct cazyme_family tokens : 140
    distinct base_family tokens   :  68

    GT4: 49 rows, present in all 5 genomes, but 33 distinct cazyme_family
         tokens — so a family every genome carries is split across 33 columns,
         most holding a single genome.

A distance, ordination or indicator-species analysis over such a matrix
measures eCAMI clustering rather than CAZyme repertoire: two genomes with
genuinely homologous GT4 enzymes share no column unless dbCAN-sub happened to
assign the identical cluster. This is the same failure the CAZYME contract
records for CGC identifiers — a per-instance label used where a comparable
feature is required (docs/DATA_CONTRACTS.md, C-INST).

Subfamily information is not lost: it remains in cazyme_table.tsv's `subfamily`
column, and `--level cazyme_family` still produces the split matrix on demand.

**Comparing against a pre-0.5.0 matrix:** the counting unit changed. A 0.4.0
row was one *domain* observation, so a gene with two GT2 domains contributed 2.
A 0.5.0 row is one *(gene, family)* observation, so it contributes 1. Values
can therefore fall for multi-domain genes even though the underlying table
roughly doubled. Domain multiplicity is not lost — it is recorded in
cazyme_table.tsv's domain_start / domain_end.


Evidence tiers — a scientific choice, not a formatting one
----------------------------------------------------------
Since canonical schema 0.5.0, cazyme_table.tsv holds every observation from all
three dbCAN tools, labelled rather than filtered. A matrix must therefore
declare which evidence it counts:

    consensus   n_tools >= 2, unclassified families excluded.  DEFAULT.
                dbCAN's own definition of a CAZyme, and the basis of most
                published dbCAN-derived results.
    resolved    all tools, unclassified families excluded.
                Maximum sensitivity over real, named families.
    all         every row, including the CAZy unclassified buckets
                (GH0, GT0, AA0). Diagnostic only — those are not families and
                must not sit alongside GH13 in a composition analysis.

The tier is not a neutral knob. Measured on the five-genome reference run it
changes GH far more than GT, and unevenly between genomes:

    genome     GH consensus -> resolved    GT consensus -> resolved
    sample1          23 -> 46                    27 -> 38
    sample2          16 -> 42                    24 -> 34
    sample3           2 -> 12                    20 -> 28
    sample4           3 -> 22                    24 -> 34
    sample5          14 -> 36                    25 -> 36

GT inflates about 1.4x uniformly; GH inflates 2.0x to 7.3x, worst in the two
genomes that look GH-poorest under consensus. A cross-genome GH comparison is
therefore NOT tier-independent, and any figure derived from one tier must say
which. Report both. See docs/DATA_CONTRACTS.md, CAZYME "Evidence tiers".

Tiers may differ in FEATURE universe as well as in counts: a class present only
in single-tool evidence has no column at all under `consensus`. Two tiers must
be aligned on their union before being compared cell by cell.

Filtering lives here, not in the row-level table: cazyme_table.tsv records every
observation and what supports it, so this choice stays visible and reversible
(docs/ARCHITECTURE.md AF-7).


Input
-----
--from-table pivots an existing canonical cazyme_table.tsv. Prefer it: it is
cheap, and it means an analyst holding only the shipped canonical tables can
rebuild every matrix without the dbCAN output tree.

--dbcan-dir re-derives the row-level table from dbCAN's three per-tool files
first, at the cost of a full re-parse per genome. It exists so the pipeline can
produce table and matrix from one invocation over the same run.


Usage
-----
    build_cazyme_matrix.py --from-table canonical/cazyme_table.tsv \\
        --tier consensus --level cazyme_family \\
        --output canonical/cazyme_matrix.tsv \\
        --presence-absence-output canonical/cazyme_presence_absence.tsv

    build_cazyme_matrix.py --from-table canonical/cazyme_table.tsv \\
        --tier resolved --level cazyme_family \\
        --output canonical/cazyme_matrix_resolved.tsv
"""

import argparse
import sys

from collections import defaultdict
from typing import Dict, Optional

import pandas as pd
from build_cazyme_table import build as build_cazyme_table
from builder_common import load_id_manifest, write_canonical


LEVELS = ("cazy_subfamily", "base_family", "cazyme_family", "cazy_class")
TIERS = ("consensus", "resolved", "all")

# Cells that carry no usable value. The row-level builder writes an empty
# string; pandas reads an empty TSV cell back as NaN. Both forms must count as
# missing — checking only for NaN, as an earlier version did, let empty strings
# through into a nameless column, which is precisely the "couldn't parse"
# stand-in a matrix must never contain.
MISSING_VALUES = frozenset({"", "NA", "nan", "None"})

# Which label columns each tier needs. Declared rather than branched, so a new
# tier is one entry rather than a new conditional.
TIER_COLUMNS = {
    "consensus": ("unclassified_family", "consensus_call"),
    "resolved": ("unclassified_family",),
    "all": (),
}


def is_missing(value) -> bool:
    """True when a cell carries no usable value, in any of its several forms."""
    if value is None:
        return True
    if isinstance(value, float) and pd.isna(value):
        return True
    return str(value).strip() in MISSING_VALUES


def is_true(series: pd.Series) -> pd.Series:
    """
    Interpret a boolean column that may have round-tripped through TSV.

    The row-level builder writes real booleans, but reading the file back gives
    the strings "True"/"False", so both must be handled identically.
    """
    return series.astype(str).str.strip().str.lower() == "true"


def select_tier(table: pd.DataFrame, tier: str) -> pd.DataFrame:
    """Keep only the rows belonging to the requested evidence tier."""
    if tier not in TIERS:
        raise ValueError(f"tier must be one of {TIERS}, got {tier!r}")

    required = TIER_COLUMNS[tier]
    missing = [column for column in required if column not in table.columns]
    if missing:
        raise ValueError(
            f"cazyme_table is missing {missing}, so tier {tier!r} cannot be applied. "
            f"This table predates canonical schema 0.5.0. Rebuild it with the "
            f"current build_cazyme_table.py, or pass --tier all and say so."
        )

    selected = table
    if "unclassified_family" in required:
        selected = selected[~is_true(selected["unclassified_family"])]
    if "consensus_call" in required:
        selected = selected[is_true(selected["consensus_call"])]

    return selected


def load_table(dbcan_dir: Optional[str],
               from_table: Optional[str],
               id_manifest: Optional[Dict[str, str]]) -> pd.DataFrame:
    """Obtain the row-level CAZYME table from whichever source was requested."""
    if (dbcan_dir is None) == (from_table is None):
        raise ValueError("Provide exactly one of --dbcan-dir or --from-table.")

    if from_table is not None:
        # comment="#" so a table or matrix carrying a provenance header reads
        # back without special handling.
        return pd.read_csv(from_table, sep="\t", dtype=str,
                           keep_default_na=False, comment="#")

    return build_cazyme_table(dbcan_dir, id_manifest=id_manifest)


def build(dbcan_dir: Optional[str] = None,
          level: str = "cazy_subfamily",
          tier: str = "consensus",
          id_manifest: Optional[Dict[str, str]] = None,
          from_table: Optional[str] = None) -> pd.DataFrame:
    """
    Build the genome x feature count matrix.

    Exactly one of `dbcan_dir` or `from_table` must be given.
    """
    if level not in LEVELS:
        raise ValueError(f"level must be one of {LEVELS}, got {level!r}")

    table = load_table(dbcan_dir, from_table, id_manifest)
    return build_from_table(table, level, tier)


def build_from_table(table: pd.DataFrame, level: str, tier: str) -> pd.DataFrame:
    """Pivot an already-loaded table. Split out so a caller can reuse the table."""
    if level not in LEVELS:
        raise ValueError(f"level must be one of {LEVELS}, got {level!r}")

    for column in ("genome_id", level):
        if column not in table.columns:
            raise ValueError(
                f"cazyme_table is missing the {column!r} column; cannot pivot."
            )

    # The genome universe is fixed BEFORE any filtering, so a genome whose every
    # observation the tier removes still keeps a zero-filled row. A genome with
    # no CAZymes in a tier is a scientific result; dropping it would silently
    # change the matrix's row universe (C-COUNT).
    genome_universe = sorted(set(table["genome_id"]))
    total_rows = len(table)

    table = select_tier(table, tier)
    excluded_by_tier = total_rows - len(table)

    # Rows with no resolvable value at the requested level (an unrecognised
    # token shape — DATA_CONTRACTS.md, "Splitting cazyme_family") are excluded
    # from the matrix rather than coerced into a nameless column. They remain in
    # cazyme_table.tsv; only the matrix drops them.
    resolvable = table[~table[level].map(is_missing)]
    unresolvable = len(table) - len(resolvable)

    if excluded_by_tier:
        print(f"# NOTE: tier {tier!r} excluded {excluded_by_tier} of {total_rows} "
              f"CAZYME rows (kept in cazyme_table.tsv, not dropped from it).",
              file=sys.stderr)
    if unresolvable:
        print(f"# NOTE: {unresolvable} row(s) had no resolvable {level!r} value "
              f"and were excluded from the matrix.", file=sys.stderr)

    if resolvable.empty:
        raise ValueError(
            f"No rows remain after applying tier {tier!r} at level {level!r}; "
            f"there is nothing to pivot."
        )

    matrix = resolvable.groupby(["genome_id", level]).size().unstack(fill_value=0)
    matrix = matrix.reindex(index=genome_universe, fill_value=0)
    matrix.index.name = "genome_id"

    # Deterministic column order: a matrix that reorders between runs is not
    # byte-comparable, and byte comparison is how non-regression is checked
    # (docs/VALIDATION.md).
    matrix = matrix[sorted(matrix.columns)]

    return matrix.reset_index()


def check_aggregation(table: pd.DataFrame,
                      fine: pd.DataFrame,
                      coarse: pd.DataFrame,
                      fine_level: str,
                      coarse_level: str) -> None:
    """
    Assert C-AGG: each coarse count equals the sum of its fine counts.

    The CAZyme levels form a hierarchy — cazy_subfamily aggregates to
    base_family, which aggregates to cazy_class — and a hierarchy that is not
    checked will eventually stop holding. The sulfatase layer already asserts
    the equivalent relationship; this brings CAZyme onto the same footing.

    Membership is taken from the table rather than from string prefixes: a
    token such as GH13_49 must not be matched to GH1 by naive prefix logic.

    Raises with the offending genome and feature.
    """
    members = defaultdict(set)
    for _, row in table.iterrows():
        fine_value, coarse_value = row[fine_level], row[coarse_level]
        if is_missing(fine_value) or is_missing(coarse_value):
            continue
        members[str(coarse_value)].add(str(fine_value))

    fine_indexed = fine.set_index("genome_id")
    coarse_indexed = coarse.set_index("genome_id")

    for genome in coarse_indexed.index:
        for feature in coarse_indexed.columns:
            declared = int(coarse_indexed.loc[genome, feature])
            parts = [p for p in members.get(str(feature), set())
                     if p in fine_indexed.columns]
            summed = int(sum(fine_indexed.loc[genome, p] for p in parts))
            if declared != summed:
                raise ValueError(
                    f"C-AGG violated for {genome} / {feature}: {coarse_level} says "
                    f"{declared}, {fine_level} parts {sorted(parts)} sum to {summed}."
                )


def build_presence_absence(matrix: pd.DataFrame) -> pd.DataFrame:
    """
    Derive an integer 0/1 presence/absence matrix from a count matrix.

    Contract (docs/DATA_CONTRACTS.md, C-PA):
        P/A[i,j] = 1 if COUNT[i,j] > 0, else 0

    Row universe, feature universe and column ordering are preserved exactly, so
    the pair stays cell-for-cell comparable.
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
                          tier: str, level: str, kind: str) -> None:
    """
    Write a matrix with a leading comment recording tier, level and kind.

    Without it, two matrices from the same run are indistinguishable on disk
    while answering different scientific questions. The line begins with "#",
    which pandas skips with comment="#" and R with comment.char="#".
    """
    write_canonical(matrix, path, sort_by=["genome_id"], stamp_run_id=False)

    with open(path, "r") as handle:
        body = handle.read()
    with open(path, "w") as handle:
        handle.write(f"# archeaflow cazyme {kind} matrix; "
                     f"tier={tier}; level={level}\n")
        handle.write(body)


def main():
    ap = argparse.ArgumentParser(
        description="Build the genome x CAZy-feature count matrix."
    )
    source = ap.add_mutually_exclusive_group(required=True)
    source.add_argument("--from-table",
                        help="Path to an existing canonical cazyme_table.tsv. Preferred.")
    source.add_argument("--dbcan-dir",
                        help="Directory of per-genome dbCAN results; re-derives the "
                             "row-level table first.")
    ap.add_argument("--level", default="cazy_subfamily", choices=list(LEVELS),
                    help="What a column is. Default: cazy_subfamily (official CAZy "
                         "subfamilies kept, eCAMI clusters stripped). base_family "
                         "aggregates that to family level. cazyme_family keeps the "
                         "raw eCAMI suffix and is NOT cross-genome comparable — see "
                         "the module docstring.")
    ap.add_argument("--tier", default="consensus", choices=list(TIERS),
                    help="Which evidence to count. Default: consensus (dbCAN's own "
                         "definition). See the module docstring — this is a "
                         "scientific choice, not a formatting one.")
    ap.add_argument("--id-manifest", default=None,
                    help="TSV of genome_id<TAB>staged_filename, written by the "
                         "Nextflow layer from each channel's meta map. When given, "
                         "genome identity comes from meta, never from a filename.")
    ap.add_argument("--output", "-o", default=None)
    ap.add_argument("--presence-absence-output", default=None,
                    help="Optional path for the integer 0/1 presence/absence matrix "
                         "derived exactly from the count matrix.")
    args = ap.parse_args()

    table = load_table(
        args.dbcan_dir,
        args.from_table,
        load_id_manifest(args.id_manifest) if args.id_manifest else None,
    )

    matrix = build_from_table(table, args.level, args.tier)

    # Whenever the requested level has a coarser parent available, the
    # aggregation invariant is checked before anything is written. A violation
    # is a defect in this builder, not a warning for the reader to weigh.
    parents = {"cazy_subfamily": "base_family", "base_family": "cazy_class"}
    parent = parents.get(args.level)
    if parent and parent in table.columns:
        check_aggregation(select_tier(table, args.tier), matrix,
                          build_from_table(table, parent, args.tier),
                          args.level, parent)

    if args.output:
        write_with_provenance(matrix, args.output, args.tier, args.level, "count")

    if args.presence_absence_output:
        write_with_provenance(build_presence_absence(matrix),
                              args.presence_absence_output,
                              args.tier, args.level, "presence-absence")

    if not args.output and not args.presence_absence_output:
        print(f"# archeaflow cazyme count matrix; tier={args.tier}; level={args.level}")
        matrix.sort_values("genome_id").to_csv(sys.stdout, sep="\t", index=False)


if __name__ == "__main__":
    main()
