#!/usr/bin/env python3
"""
build_ssu_heterogeneity_table.py — intragenomic 16S rRNA heterogeneity.

Purpose
-------
Quantifies sequence heterogeneity among 16S rRNA gene copies recovered from
a single genome assembly.

This is an intragenomic measure: it describes sequence variation among
multiple rRNA gene copies within one genome. It must not be interpreted as
diversity among organisms, evolutionary distance, or phylogenetic branch
length.

Why this belongs in an extremophile-focused pipeline
-----------------------------------------------------
Intragenomic 16S rRNA heterogeneity is widespread but is usually modest.
Highly divergent copies have nevertheless been reported among thermophiles
and halophiles, making explicit measurement particularly relevant to an
extremophile-oriented comparative genomics workflow.

A copy count alone is therefore insufficient. Two genomes may each contain
three 16S rRNA copies while one has nearly identical copies and the other has
substantially divergent copies. This builder reports that distinction.

SCIENTIFIC BOUNDARY
-------------------
This is a descriptive intragenomic rRNA QC metric based on observed sequence
differences after deterministic global sequence alignment.

It is NOT:

    - an evolutionary distance;
    - a phylogenetic branch length;
    - a model-corrected substitution distance;
    - a substitute for structural rRNA alignment;
    - evidence, by itself, of taxonomic or biological distinctness.

The reported distance is uncorrected p-distance. No K2P, GTR, or other
substitution model is fitted.

This choice is deliberate: the purpose is QC characterization rather than
estimation of evolutionary distance. The output should therefore be read as
a measure of observed intragenomic sequence heterogeneity.

ALIGNMENT METHOD
----------------
Pairwise global alignment uses the Needleman-Wunsch algorithm with an affine
gap-penalty model (Gotoh formulation).

Scoring contract:

    match          +1
    mismatch       -1
    gap open      -10
    gap extend     -1

The parameters are written into every output row for reproducibility.

DISTANCE DEFINITION
-------------------
For each pair of 16S copies:

    p-distance (%) =
        100 × mismatched comparable nucleotide columns
        / comparable nucleotide columns

A comparable column is one in which both aligned sequences contain a
recognized nucleotide (A, C, G, T, or U).

Columns containing a gap or an ambiguous/non-nucleotide character are not
used in the nucleotide-distance denominator.

Gap structure is therefore reported independently rather than being
converted directly into nucleotide divergence.

PAIRWISE SUMMARY
----------------
For genomes containing at least two copies, the builder reports:

    ssu_max_divergence_pct
        Maximum pairwise p-distance.

    ssu_mean_divergence_pct
        Mean pairwise p-distance.

    ssu_comparisons
        Number of pairwise comparisons.

    ssu_identical_pairs
        Number of pairwise comparisons for which the two original sequences
        are exactly identical apart from case.

    ssu_length_min
        Minimum observed copy length.

    ssu_length_max
        Maximum observed copy length.

    ssu_max_gap_run_bp
        Maximum contiguous alignment-gap run observed in any pair.

A single-copy genome cannot provide an intragenomic heterogeneity estimate.
Its divergence fields therefore remain empty rather than being reported as
zero.

REPRESENTATIVE-SEQUENCE PROVENANCE
----------------------------------
Representative 16S selection is a downstream comparative/phylogenetic
operation, not a prerequisite for the QC measurement.

The heterogeneity calculation therefore depends only on the 16S copies
produced by EXTRACT_16S.

When representative-selection provenance is available, the following fields
are populated:

    ssu_representative_id
    ssu_representative_contig
    ssu_selection_rule

When no selection file is available, those provenance fields remain empty and
ssu_selection_status records that no representative was supplied.

Thus:

    EXTRACT_16S
        ├──> SSU heterogeneity QC
        └──> SELECT_REPRESENTATIVE_16S
                    └──> comparative analysis

No downstream phylogenetic decision is required to calculate the QC metric.

LIMITATIONS
-----------
This feature is intentionally a sequence-level QC measurement.

    - p-distance does not correct for multiple substitutions at the same
      site;
    - sequence-only alignment does not explicitly model 16S secondary
      structure;
    - alignment results depend on the stated scoring parameters;
    - no universal biological threshold is imposed.

The resulting values should therefore be used to identify genomes or copies
that merit further inspection, not as standalone phylogenetic conclusions.

Usage
-----
    build_ssu_heterogeneity_table.py \
        --ssu-dir extract_16s \
        --selection-dir selection \
        --output ssu_heterogeneity_table.tsv
"""

import argparse
import csv
import sys
from itertools import combinations
from pathlib import Path
from typing import Dict, List, Optional, Tuple


# ---------------------------------------------------------------------------
# Computational contract
# ---------------------------------------------------------------------------

MATCH = 1
MISMATCH = -1
GAP_OPEN = -10
GAP_EXTEND = -1

ALIGNMENT_METHOD = "needleman_wunsch_gotoh"
DISTANCE_METHOD = "p_distance"

NUCLEOTIDES = set("ACGTUacgtu")


# ---------------------------------------------------------------------------
# FASTA parsing
# ---------------------------------------------------------------------------

def read_fasta(path: Path) -> List[Tuple[str, str]]:
    """Read a FASTA file into ordered (header, sequence) pairs."""
    records: List[Tuple[str, str]] = []
    header: Optional[str] = None
    chunks: List[str] = []

    with path.open() as handle:
        for raw_line in handle:
            line = raw_line.strip()

            if not line:
                continue

            if line.startswith(">"):
                if header is not None:
                    records.append((header, "".join(chunks)))

                header = line[1:]
                chunks = []
            else:
                chunks.append(line)

    if header is not None:
        records.append((header, "".join(chunks)))

    return records


# ---------------------------------------------------------------------------
# Global affine-gap alignment
# ---------------------------------------------------------------------------

def align(a: str, b: str) -> Tuple[str, str]:
    """
    Global Needleman-Wunsch alignment with affine gap penalties.

    This is a Gotoh-style three-state dynamic-programming implementation:

        M  : alignment ends in match/mismatch
        X  : alignment ends in a gap in sequence b
        Y  : alignment ends in a gap in sequence a

    Returns the two aligned sequences.
    """
    n, m = len(a), len(b)
    neg_inf = float("-inf")

    m_state = [
        [neg_inf] * (m + 1)
        for _ in range(n + 1)
    ]
    x_state = [
        [neg_inf] * (m + 1)
        for _ in range(n + 1)
    ]
    y_state = [
        [neg_inf] * (m + 1)
        for _ in range(n + 1)
    ]

    m_state[0][0] = 0.0

    for i in range(1, n + 1):
        x_state[i][0] = GAP_OPEN + (i - 1) * GAP_EXTEND

    for j in range(1, m + 1):
        y_state[0][j] = GAP_OPEN + (j - 1) * GAP_EXTEND

    for i in range(1, n + 1):
        for j in range(1, m + 1):
            score = (
                MATCH
                if a[i - 1].upper() == b[j - 1].upper()
                else MISMATCH
            )

            m_state[i][j] = (
                max(
                    m_state[i - 1][j - 1],
                    x_state[i - 1][j - 1],
                    y_state[i - 1][j - 1],
                )
                + score
            )

            x_state[i][j] = max(
                m_state[i - 1][j] + GAP_OPEN,
                x_state[i - 1][j] + GAP_EXTEND,
            )

            y_state[i][j] = max(
                m_state[i][j - 1] + GAP_OPEN,
                y_state[i][j - 1] + GAP_EXTEND,
            )

    i, j = n, m

    state_scores = {
        "M": m_state[i][j],
        "X": x_state[i][j],
        "Y": y_state[i][j],
    }
    state = max(state_scores, key=state_scores.get)

    left: List[str] = []
    right: List[str] = []

    while i > 0 or j > 0:
        if state == "M" and i > 0 and j > 0:
            left.append(a[i - 1])
            right.append(b[j - 1])

            score = (
                MATCH
                if a[i - 1].upper() == b[j - 1].upper()
                else MISMATCH
            )

            previous = m_state[i][j] - score

            i -= 1
            j -= 1

            if abs(x_state[i][j] - previous) < 1e-9:
                state = "X"
            elif abs(y_state[i][j] - previous) < 1e-9:
                state = "Y"
            else:
                state = "M"

        elif state == "X" and i > 0:
            left.append(a[i - 1])
            right.append("-")

            opened = (
                abs(
                    x_state[i][j]
                    - (m_state[i - 1][j] + GAP_OPEN)
                )
                < 1e-9
            )

            i -= 1
            state = "M" if opened else "X"

        elif state == "Y" and j > 0:
            left.append("-")
            right.append(b[j - 1])

            opened = (
                abs(
                    y_state[i][j]
                    - (m_state[i][j - 1] + GAP_OPEN)
                )
                < 1e-9
            )

            j -= 1
            state = "M" if opened else "Y"

        elif i > 0:
            # Defensive fallback for traceback at matrix boundaries.
            left.append(a[i - 1])
            right.append("-")
            i -= 1

        elif j > 0:
            left.append("-")
            right.append(b[j - 1])
            j -= 1

    return "".join(reversed(left)), "".join(reversed(right))


# ---------------------------------------------------------------------------
# Pairwise comparison
# ---------------------------------------------------------------------------

def compare(a: str, b: str) -> Tuple[float, int, int]:
    """
    Compare two 16S copies.

    Returns:
        (p_distance_pct, comparable_columns, gap_columns)

    Ambiguous/non-nucleotide symbols are excluded from the p-distance
    denominator. Columns containing an actual gap are counted separately as
    alignment-gap columns.
    """
    left, right = align(a, b)

    comparable = 0
    mismatches = 0
    gap_columns = 0

    for x, y in zip(left, right):
        x_is_nt = x in NUCLEOTIDES
        y_is_nt = y in NUCLEOTIDES

        if x_is_nt and y_is_nt:
            comparable += 1

            if x.upper() != y.upper():
                mismatches += 1

        elif x == "-" or y == "-":
            gap_columns += 1

        # Any other case is an ambiguous/non-nucleotide comparison and is
        # excluded from the distance denominator.

    distance = (
        round(100.0 * mismatches / comparable, 4)
        if comparable
        else 0.0
    )

    return distance, comparable, gap_columns


def longest_gap_run(a: str, b: str) -> int:
    """Return the longest contiguous alignment-gap run for two copies."""
    left, right = align(a, b)

    longest = 0
    run = 0

    for x, y in zip(left, right):
        if x == "-" or y == "-":
            run += 1
            longest = max(longest, run)
        else:
            run = 0

    return longest


# ---------------------------------------------------------------------------
# Representative-selection provenance
# ---------------------------------------------------------------------------

def read_selection(path: Optional[Path]) -> Dict[str, str]:
    """
    Read representative-selection provenance.

    Selection is consumed, not re-derived, so the representative-selection
    rule has one authoritative implementation in SELECT_REPRESENTATIVE_16S.
    """
    if path is None or not path.exists():
        return {}

    with path.open(newline="") as handle:
        rows = list(csv.DictReader(handle, delimiter="\t"))

    return rows[0] if rows else {}


# ---------------------------------------------------------------------------
# Per-genome summary
# ---------------------------------------------------------------------------

def summarise(
    genome_id: str,
    records: List[Tuple[str, str]],
    selection: Dict[str, str],
) -> dict:
    """Compute the intragenomic 16S heterogeneity row for one genome."""
    sequences = [
        sequence
        for _, sequence in records
        if sequence
    ]

    lengths = [len(sequence) for sequence in sequences]

    representative_id = selection.get(
        "representative_id",
        "",
    )
    representative_contig = selection.get(
        "representative_contig",
        "",
    )
    selection_rule = selection.get(
        "selection_rule",
        "",
    )

    row = {
        "genome_id": genome_id,
        "ssu_copy_count": len(sequences),

        # Maxima and means over an empty set are undefined and stay blank.
        # Counts over an empty set are zero: a single-copy genome forms no
        # pairs, so zero of its pairs are identical. Both statements are true
        # and they are different, which is why the two are not given the same
        # placeholder.
        "ssu_max_divergence_pct": "",
        "ssu_mean_divergence_pct": "",
        "ssu_identical_pairs": 0,
        "ssu_comparisons": 0,

        "ssu_length_min": min(lengths) if lengths else "",
        "ssu_length_max": max(lengths) if lengths else "",
        "ssu_max_gap_run_bp": "",

        "ssu_representative_id": representative_id,
        "ssu_representative_contig": representative_contig,
        "ssu_selection_rule": selection_rule,
        "ssu_selection_status": (
            "selected"
            if selection
            else "not_selected"
        ),

        # Computational provenance.
        "ssu_alignment_method": ALIGNMENT_METHOD,
        "ssu_match": MATCH,
        "ssu_mismatch": MISMATCH,
        "ssu_gap_open": GAP_OPEN,
        "ssu_gap_extend": GAP_EXTEND,
        "ssu_distance_method": DISTANCE_METHOD,
    }

    # No pairwise estimate is possible with fewer than two copies.
    if len(sequences) < 2:
        return row

    distances: List[float] = []
    gap_runs: List[int] = []
    identical_pairs = 0

    for left, right in combinations(sequences, 2):
        distance, _comparable, _gap_columns = compare(
            left,
            right,
        )

        distances.append(distance)
        gap_runs.append(
            longest_gap_run(left, right)
        )

        # "Identical" means the original sequences are exactly equal,
        # apart from case. It is deliberately not inferred from p-distance,
        # because ambiguous bases must not turn into false identity.
        if left.upper() == right.upper():
            identical_pairs += 1

    row.update(
        {
            "ssu_max_divergence_pct": round(
                max(distances),
                4,
            ),
            "ssu_mean_divergence_pct": round(
                sum(distances) / len(distances),
                4,
            ),
            "ssu_identical_pairs": identical_pairs,
            "ssu_comparisons": len(distances),
            "ssu_max_gap_run_bp": max(gap_runs),
        }
    )

    return row


# ---------------------------------------------------------------------------
# Canonical column contract
# ---------------------------------------------------------------------------

COLUMNS = [
    "genome_id",

    "ssu_copy_count",
    "ssu_comparisons",
    "ssu_max_divergence_pct",
    "ssu_mean_divergence_pct",
    "ssu_identical_pairs",

    "ssu_length_min",
    "ssu_length_max",
    "ssu_max_gap_run_bp",

    "ssu_representative_id",
    "ssu_representative_contig",
    "ssu_selection_rule",
    "ssu_selection_status",

    "ssu_alignment_method",
    "ssu_match",
    "ssu_mismatch",
    "ssu_gap_open",
    "ssu_gap_extend",
    "ssu_distance_method",

    "run_id",
]


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main() -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Build the canonical intragenomic 16S rRNA "
            "heterogeneity table."
        )
    )

    parser.add_argument(
        "--ssu-dir",
        required=True,
        help=(
            "Directory containing <sample>.16S.fasta files "
            "produced by EXTRACT_16S."
        ),
    )

    parser.add_argument(
        "--selection-dir",
        default=None,
        help=(
            "Optional directory containing "
            "<sample>.16S.selection.tsv files from "
            "SELECT_REPRESENTATIVE_16S. If absent, "
            "representative provenance is left empty."
        ),
    )

    parser.add_argument(
        "--run-id",
        default="",
        help="Pipeline run identifier; first eight characters are recorded.",
    )

    parser.add_argument(
        "--output",
        "-o",
        required=True,
        help="Output TSV path.",
    )

    args = parser.parse_args()

    ssu_dir = Path(args.ssu_dir)

    fastas = sorted(
        ssu_dir.glob("*.16S.fasta")
    )

    if not fastas:
        raise SystemExit(
            f"ERROR: no *.16S.fasta files found under {ssu_dir}."
        )

    selection_dir = (
        Path(args.selection_dir)
        if args.selection_dir
        else None
    )

    rows = []

    for fasta in fastas:
        sample_id = fasta.name.replace(
            ".16S.fasta",
            "",
        )

        records = read_fasta(fasta)

        selection_path = (
            selection_dir
            / f"{sample_id}.16S.selection.tsv"
            if selection_dir
            else None
        )

        selection = read_selection(
            selection_path
        )

        if selection_dir is not None and not selection:
            print(
                f"# NOTE: {sample_id}: no representative-selection "
                "provenance; representative fields remain empty.",
                file=sys.stderr,
            )

        row = summarise(
            sample_id,
            records,
            selection,
        )

        row["run_id"] = args.run_id[:8]

        rows.append(
            {
                column: row.get(column, "")
                for column in COLUMNS
            }
        )

        print(
            f"# {sample_id}: "
            f"{row['ssu_copy_count']} copies, "
            f"max divergence "
            # `or` would report a genuine 0.0% as unmeasured: a genome whose
            # copies are identical is a real measurement, not a missing one.
            f"{row['ssu_max_divergence_pct']}%"
            if row["ssu_max_divergence_pct"] != ""
            else "n/a",
            file=sys.stderr,
        )

    output = Path(args.output)
    output.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    with output.open(
        "w",
        newline="",
    ) as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS, delimiter="\t", lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


if __name__ == "__main__":
    main()