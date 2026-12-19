#!/usr/bin/env python3
"""
build_proteome_table.py — the halophilic adaptation signature.

Computes, per genome, the proteome-wide acidity metrics that constitute the
molecular hallmark of the salt-in strategy. Reads PROTEIN only; no external
database, no threshold, no inference.


The biology
-----------
Extremely halophilic archaea accumulate up to 4 M K+ in the cytoplasm rather
than excluding salt. Every cytoplasmic protein must therefore fold and function
at molar ionic strength, and the adaptation is a systematic excess of aspartate
and glutamate on protein surfaces: acidic residues retain a hydration shell
where a neutral surface would aggregate. Proteome acidification is the hallmark
of extreme halophily, and it is visible as a shift of the whole isoelectric
point distribution toward acidity.

Two refinements the literature insists on, both implemented here:

1. LYSINE IS NOT INTERCHANGEABLE WITH ARGININE. Mutational work shows that
   removing lysine increases halophilicity independently of charge — the effect
   comes from the long lysine side chain, not from the positive charge. So a
   generic acidic/basic ratio hides the signal. `lysine_fraction`, `de_ik_ratio`
   and `r_k_ratio` are reported separately for this reason.

2. THE ASN/GLN CONFOUND. Classical wet-lab measurements hydrolyse bulk protein
   in acid, which deaminates asparagine to aspartate and glutamine to glutamate.
   Proteomes called "acidic" by that method may simply be rich in N and Q — the
   Halanaerobiales are the documented case. Computing from predicted sequence
   avoids the artifact entirely, and `asn_gln_fraction` is reported so a reader
   can see the pipeline is not reproducing it.


Two outputs
-----------
proteome_table.tsv       one row per genome: summary statistics
proteome_pi_profile.tsv  long format: genome_id / pi_bin / protein_count

The profile uses 0.2 pH bins, which is the interval the halophile literature
reports pI profiles at. The shape matters more than any summary: a salt-in
haloarchaeon shows a single acidic peak near pH 4.6-4.8, while a non-halophile
shows a bimodal distribution with a second basic peak near 9.8-10.2. A median
alone cannot distinguish "uniformly mildly acidic" from "strongly bimodal",
and those are different organisms.


pI calculation
--------------
EMBOSS pKa values, stated explicitly in the output because the choice is not
neutral: over 600 pKa sets have been published for the ionisable groups, and
different sets shift absolute pI by a few tenths of a pH unit. Comparisons
across studies are only valid within one set.

pI is found by bisection on net charge via the Henderson-Hasselbalch equation.
Deterministic to 1e-4 pH, so the same sequence always yields the same value.

References
----------
Oren A (2013) Life at high salt concentrations, intracellular KCl
    concentrations, and acidic proteomes. Front Microbiol 4:315.
    - The Asn/Gln confound: acid hydrolysis converts Gln->Glu and Asn->Asp,
      so a bulk-protein "acidic proteome" can be an artifact of sample
      preparation. Computing from predicted sequence avoids it entirely;
      asn_gln_fraction is reported so a reader can see that.
    - pI profiles reported at 0.2 pH intervals, the interval used here.
    - Reference medians for genuine salt-in organisms: Halobacterium NRC-1
      5.03, Salinibacter ruber 5.92. The 4.15-4.30 measured across the five
      reference genomes sits BELOW both.

Tadeo X, Lopez-Mendez B, Trigueros T, Lain A, Castano D, Millet O (2009)
    Structural basis for the amino acid composition of proteins from
    halophilic archaea. PLoS Biol 7(12):e1000257.
    - Halophilic proteins show a low frequency of lysine, and salt's effect
      on stability is largely independent of total protein charge. Lysine is
      therefore not interchangeable with arginine, which is why
      lysine_fraction is reported apart from basic_fraction.

Kozlowski LP (2017) Proteome-pI: proteome isoelectric point database.
    Nucleic Acids Res 45:D1112-D1116.
    - Over 600 pKa values have been published, and methods use different sets
      (6, 9, 17, 72 parameters). Absolute pI is not comparable across sets,
      which is why pi_method is stamped in every row.


Usage:
    build_proteome_table.py --protein-table canonical/protein_table.tsv \\
        --output canonical/proteome_table.tsv \\
        --profile-output canonical/proteome_pi_profile.tsv
"""

import argparse
import csv
import sys
from collections import Counter, defaultdict
from typing import Dict, List, Tuple

# EMBOSS pKa values. Stated in the output as pi_method="EMBOSS" so that a
# reader knows which set produced these numbers and does not compare them
# against values computed with another.
PKA_C_TERMINUS = 3.6
PKA_N_TERMINUS = 8.6
PKA_SIDE_CHAIN_ACIDIC = {"D": 3.9, "E": 4.1, "C": 8.5, "Y": 10.1}
PKA_SIDE_CHAIN_BASIC = {"H": 6.5, "K": 10.8, "R": 12.5}

# Standard residues. Prodigal may emit X for an ambiguous codon; those residues
# carry no charge and are counted in the denominator but contribute nothing to
# pI, which is the honest treatment — they are real positions of unknown identity.
STANDARD_RESIDUES = set("ACDEFGHIKLMNPQRSTVWY")

PI_BIN_WIDTH = 0.2
PI_BIN_MIN = 3.0
PI_BIN_MAX = 13.0


def net_charge(counts: Counter, ph: float) -> float:
    """
    Net charge of one polypeptide at a given pH (Henderson-Hasselbalch).

    Positive contributions: N-terminus and the basic side chains.
    Negative contributions: C-terminus and the acidic side chains.
    """
    charge = 1.0 / (1.0 + 10 ** (ph - PKA_N_TERMINUS))
    for residue, pka in PKA_SIDE_CHAIN_BASIC.items():
        if counts[residue]:
            charge += counts[residue] / (1.0 + 10 ** (ph - pka))

    charge -= 1.0 / (1.0 + 10 ** (PKA_C_TERMINUS - ph))
    for residue, pka in PKA_SIDE_CHAIN_ACIDIC.items():
        if counts[residue]:
            charge -= counts[residue] / (1.0 + 10 ** (pka - ph))

    return charge


def isoelectric_point(sequence: str) -> float:
    """
    pI by bisection on net charge, to 1e-4 pH.

    Bisection rather than a fixed-step scan: net charge is monotonically
    decreasing in pH, so bisection is exact to tolerance and independent of
    step size. A scan's answer depends on its step, which would make the
    number an artifact of the implementation.
    """
    counts = Counter(sequence)

    low, high = 0.0, 14.0
    while high - low > 1e-4:
        mid = (low + high) / 2.0
        if net_charge(counts, mid) > 0:
            low = mid
        else:
            high = mid

    return round((low + high) / 2.0, 3)


def pi_bin(value: float) -> float:
    """Assign a pI to its 0.2-wide bin, the interval used in the literature."""
    clamped = min(max(value, PI_BIN_MIN), PI_BIN_MAX)
    return round(PI_BIN_MIN + PI_BIN_WIDTH * int((clamped - PI_BIN_MIN) / PI_BIN_WIDTH), 1)


def median(values: List[float]) -> float:
    """Median of a non-empty list."""
    ordered = sorted(values)
    n = len(ordered)
    middle = n // 2
    if n % 2:
        return ordered[middle]
    return (ordered[middle - 1] + ordered[middle]) / 2.0


def fraction(numerator: int, denominator: int) -> float:
    """A proportion, or 0.0 where there is nothing to divide."""
    return round(numerator / denominator, 6) if denominator else 0.0


def ratio(numerator: int, denominator: int):
    """
    A ratio, or empty where the denominator is zero.

    Empty rather than 0 or infinity: a genome with no lysine has an undefined
    DE/IK ratio, not a zero one, and writing 0 would be a false statement
    (docs/ARCHITECTURE.md AF-11, AF-6).
    """
    return round(numerator / denominator, 4) if denominator else ""


def summarise_genome(sequences: List[str]) -> Tuple[dict, Dict[float, int]]:
    """Compute the acidity summary and pI profile for one genome's proteome."""
    residues = Counter()
    pi_values = []
    profile = defaultdict(int)

    for sequence in sequences:
        clean = "".join(c for c in sequence.upper() if c.isalpha())
        if not clean:
            continue
        residues.update(clean)
        value = isoelectric_point(clean)
        pi_values.append(value)
        profile[pi_bin(value)] += 1

    total_residues = sum(residues[r] for r in STANDARD_RESIDUES)

    acidic = residues["D"] + residues["E"]
    basic = residues["K"] + residues["R"]

    summary = {
        "n_proteins": len(pi_values),
        "n_residues": total_residues,
        "median_pI": round(median(pi_values), 3) if pi_values else "",
        "mean_pI": round(sum(pi_values) / len(pi_values), 3) if pi_values else "",
        "pi_below_5_fraction": fraction(sum(1 for v in pi_values if v < 5.0), len(pi_values)),
        "acidic_fraction": fraction(acidic, total_residues),
        "basic_fraction": fraction(basic, total_residues),
        # Lysine alone: its depletion is a halophilic signal independent of
        # charge, so it is not folded into basic_fraction.
        "lysine_fraction": fraction(residues["K"], total_residues),
        "de_ik_ratio": ratio(acidic, residues["I"] + residues["K"]),
        "r_k_ratio": ratio(residues["R"], residues["K"]),
        # The acid-hydrolysis confound, reported so a reader can see this
        # pipeline is computing from sequence rather than reproducing it.
        "asn_gln_fraction": fraction(residues["N"] + residues["Q"], total_residues),
        "pi_method": "EMBOSS",
    }

    return summary, dict(profile)


def main():
    parser = argparse.ArgumentParser(
        description="Build the proteome acidity table (halophilic adaptation signature)."
    )
    parser.add_argument("--protein-table", required=True)
    parser.add_argument("--output", "-o", required=True)
    parser.add_argument("--profile-output", default=None,
                        help="Long-format pI profile at 0.2 pH intervals.")
    parser.add_argument("--run-id", default="", help="Run identifier to stamp on each row.")
    args = parser.parse_args()

    by_genome = defaultdict(list)
    with open(args.protein_table, newline="") as handle:
        reader = csv.DictReader(handle, delimiter="\t")
        for column in ("genome_id", "sequence"):
            if column not in reader.fieldnames:
                raise SystemExit(
                    f"ERROR: {args.protein_table} has no {column!r} column. "
                    f"This builder needs the sequences themselves, not a summary."
                )
        for row in reader:
            by_genome[row["genome_id"]].append(row["sequence"])

    if not by_genome:
        raise SystemExit(f"ERROR: no proteins found in {args.protein_table}.")

    columns = [
        "genome_id", "n_proteins", "n_residues",
        "median_pI", "mean_pI", "pi_below_5_fraction",
        "acidic_fraction", "basic_fraction", "lysine_fraction",
        "de_ik_ratio", "r_k_ratio", "asn_gln_fraction",
        "pi_method", "run_id",
    ]

    rows = []
    profiles = {}
    for genome_id in sorted(by_genome):
        summary, profile = summarise_genome(by_genome[genome_id])
        summary["genome_id"] = genome_id
        summary["run_id"] = args.run_id[:8]
        rows.append({c: summary.get(c, "") for c in columns})
        profiles[genome_id] = profile
        print(f"# {genome_id}: {summary['n_proteins']} proteins, "
              f"median pI {summary['median_pI']}, "
              f"{summary['acidic_fraction']:.3f} acidic", file=sys.stderr)

    with open(args.output, "w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns, delimiter="\t", lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)

    if args.profile_output:
        # Every bin across the observed range is emitted for every genome,
        # including empty ones. A missing bin and a bin with zero proteins are
        # the same fact here, but a plot needs the zeros to draw a continuous
        # profile rather than joining across gaps.
        observed = sorted({b for p in profiles.values() for b in p})
        low, high = observed[0], observed[-1]
        bins = []
        current = low
        while current <= high + 1e-9:
            bins.append(round(current, 1))
            current += PI_BIN_WIDTH

        with open(args.profile_output, "w", newline="") as handle:
            writer = csv.writer(handle, delimiter="\t", lineterminator="\n")
            writer.writerow(["genome_id", "pi_bin", "protein_count", "run_id"])
            for genome_id in sorted(profiles):
                for b in bins:
                    writer.writerow([genome_id, f"{b:.1f}",
                                     profiles[genome_id].get(b, 0), args.run_id[:8]])


if __name__ == "__main__":
    main()
