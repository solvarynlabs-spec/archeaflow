#!/usr/bin/env python3
"""
build_cazyme_report.py — ArcheaFlow CAZyme & Carbohydrate Functional Landscape.

Increment 1–2: report shell, provenance, evidence badges, CGC Atlas, genomic
locus view, CAZyme repertoire, evidence-tier comparison and family distribution.

Frontend polish in 0.2.1 changes presentation and navigation only. Analytical
semantics, canonical inputs, tier definitions, matrix cross-checks and CGC logic
remain unchanged.

Reads CANONICAL TABLES ONLY. Never raw dbCAN output. That is what makes the
report reproducible from an archived canonical directory alone, with no
pipeline, no databases and no network.


EVIDENCE SEMANTICS
------------------
This report carries several distinct evidence paths and does not reconcile
them.

`gene_type` is dbCAN's single primary gene-type call in the CGC context. It is
not a complete representation of every annotation on the gene: a gene may have
`gene_type = CAZyme` while also carrying a sulfatase annotation. Sulfatase
identification therefore uses `is_sulfatase`, derived upstream from the
complete annotation field, and never `gene_type`.

`is_cazyme` means "dbCAN assigned this gene as a CAZyme in the CGC context".
The canonical `cazyme_table` is a different observation, derived from the
configured annotation workflow across several tools. A gene may appear in one
and not the other. This report does not union, overwrite or correct either.

Counts therefore allow OVERLAPPING categories. A gene that is both a CAZyme
and a sulfatase contributes to both tallies, and the totals do not sum to the
gene count. That is correct, and the interface says so.


SCALE
-----
Loci are drawn at a constant pixels-per-kilobase factor, following the
convention established by clinker/clustermap.js (15 px per 1000 bp by
default). A cluster's drawn width therefore reflects its actual span: an 8 kb
cluster is visibly shorter than a 37 kb one.

Normalising every cluster to a fixed pixel width would be easier and would
destroy exactly the information a locus view exists to convey.

Genes are arrows with separate body height, tip height and tip length. The tip
is capped at the gene's own width so that a short gene renders as a stub
rather than as a pure triangle, which would read as a different glyph.


Usage:
    build_cazyme_report.py --canonical-dir canonical \\
        --output cazyme_report.html
"""

import argparse
import csv
import html
import json
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

# Single source of truth for the generator version. Rendered in the footer and
# in the header source strip; never written literally anywhere else, so the two
# cannot drift apart.
REPORT_VERSION = "0.3.2"

# Drawing constants. Named rather than inline so the locus grammar is stated
# in one place and can be tuned without hunting through the SVG code.
PX_PER_KB = 15.0          # clustermap.js default
TRACK_HEIGHT = 46
GENE_BODY_HEIGHT = 18
GENE_TIP_HEIGHT = 26
GENE_TIP_LENGTH = 9       # capped per gene, see arrow_points()
MARGIN_LEFT = 90
MARGIN_RIGHT = 30

# There is deliberately NO minimum track width.
#
# An earlier version clamped the track to 420 px, producing two regimes:
# clusters above ~28 kb drawn at the declared 15 px/kb, everything below
# stretched to a fixed width. Observed once on the 2026-08 five-genome
# reference run — a 2,364 bp cluster rendered 1,185% wider than its stated
# scale while a 36,988 bp cluster
# rendered correctly — an inconsistency worse than a uniformly wrong scale,
# because it varied by cluster and was undeclared.
#
# A ~2 kb cluster is therefore ~35 px wide by default. That is correct, and it
# is small. The zoom control makes such loci inspectable without changing what
# the default scale claims.
ZOOM_STEPS = [5, 10, 15, 22, 30, 45, 60]

# Semantic categories. Colourblind-safe, no red/green pairing, and nothing that
# implies quality: a CAZyme family is not good or bad.
ROLE_COLOURS = {
    "cazyme":      "#2c7fb8",
    "transporter": "#7fbc41",
    "tf":          "#d95f0e",
    "stp":         "#8073ac",
    "sulfatase":   "#c51b7d",
    "peptidase":   "#01665a",
    "other":       "#b8bcc0",
}

ROLE_LABELS = {
    "cazyme": "CAZyme",
    "transporter": "Transporter",
    "tf": "Transcription factor",
    "stp": "STP / accessory",
    "sulfatase": "Sulfatase",
    "peptidase": "Peptidase",
    "other": "Not typed by dbCAN",
}

# Fill follows this precedence when a gene carries several annotations. The
# overlap is NOT hidden by the choice: a second annotation is drawn as a
# distinct stroke and listed in the badge, so the gene reads as both.
ROLE_PRECEDENCE = ["cazyme", "sulfatase", "transporter", "tf", "peptidase", "stp"]

FLAG_TO_ROLE = {
    "is_cazyme": "cazyme",
    "is_transporter": "transporter",
    "is_tf": "tf",
    "is_stp": "stp",
    "is_sulfatase": "sulfatase",
    "is_peptidase": "peptidase",
}
def read_tsv(path: Path) -> List[dict]:
    """Read a canonical TSV, skipping provenance comment lines."""
    with path.open(newline="") as handle:
        lines = [ln for ln in handle if not ln.startswith("#")]
    return list(csv.DictReader(lines, delimiter="\t"))

def is_true(value) -> bool:
    """Canonical booleans are written as the strings True/False."""
    return str(value).strip().lower() == "true"

def read_provenance(path: Path) -> dict:
    """
    Read the run block and database fingerprints from provenance.yml.

    Deliberately a small parser rather than PyYAML: this generator must run
    wherever the canonical directory is, and the file's structure is shallow
    and fully known.
    """
    if not path.is_file():
        return {}

    run: Dict[str, str] = {}
    databases: Dict[str, Dict[str, str]] = {}
    section = None
    current_db = None

    for raw in path.read_text().splitlines():
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        indent = len(raw) - len(raw.lstrip())
        line = raw.strip()
        if ":" not in line:
            continue
        key, _, value = line.partition(":")
        key, value = key.strip(), value.strip().strip('"')

        if indent == 0:
            section = key
            current_db = None
        elif indent == 2:
            if section == "run":
                run[key] = value
            elif section == "databases":
                current_db = key
                databases[current_db] = {}
        elif indent >= 4 and section == "databases" and current_db:
            databases[current_db][key] = value

    return {"run": run, "databases": databases}


def summarise_clusters(genes: List[dict]) -> List[dict]:
    """
    One row per CGC, derived deterministically from the gene-level table.

    Counts use the is_* flags, never gene_type: a gene typed CAZyme that also
    carries a sulfatase annotation must contribute to BOTH tallies. Categories
    therefore overlap and the counts do not sum to n_genes.
    """
    grouped: Dict[tuple, List[dict]] = defaultdict(list)
    for gene in genes:
        grouped[(gene["genome_id"], gene["cgc_id"])].append(gene)

    clusters = []
    for (genome_id, cgc_id), members in sorted(grouped.items()):
        coords = [(int(g["gene_start"]), int(g["gene_stop"]))
                  for g in members if g["gene_start"] and g["gene_stop"]]
        start = min(c[0] for c in coords) if coords else None
        end = max(c[1] for c in coords) if coords else None

        contigs = sorted({g["contig_id"] for g in members if g["contig_id"]})

        clusters.append({
            "genome_id": genome_id,
            "cgc_id": cgc_id,
            # A cluster is contiguous on one contig by definition, but the
            # value is read rather than assumed; a multi-contig cluster would
            # be a data problem worth seeing, not one to hide.
            "contig_id": ";".join(contigs),
            "start": start,
            "end": end,
            "span_bp": (end - start + 1) if (start is not None and end is not None) else None,
            "n_genes": len(members),
            "n_cazyme": sum(1 for g in members if is_true(g["is_cazyme"])),
            "n_transporter": sum(1 for g in members if is_true(g["is_transporter"])),
            "n_tf": sum(1 for g in members if is_true(g["is_tf"])),
            "n_stp": sum(1 for g in members if is_true(g["is_stp"])),
            "n_sulfatase": sum(1 for g in members if is_true(g["is_sulfatase"])),
            "n_peptidase": sum(1 for g in members if is_true(g["is_peptidase"])),
            "n_untyped": sum(1 for g in members if int(g["n_annotations"] or 0) == 0),
            "cazyme_families": sorted({
                f for g in members for f in (g["cazyme_family"] or "").split(";") if f
            }),
            "sulfatase_tokens": sorted({
                s for g in members for s in (g["sulfatase_token"] or "").split(";") if s
            }),
        })

    return clusters


def gene_roles(gene: dict) -> List[str]:
    """Every role this gene carries, in precedence order. May be several."""
    roles = [role for flag, role in FLAG_TO_ROLE.items() if is_true(gene.get(flag))]
    return [r for r in ROLE_PRECEDENCE if r in roles] or ["other"]


def prepare_genes(genes: List[dict]) -> List[dict]:
    """Reduce the gene table to what the browser needs, preserving evidence."""
    prepared = []
    for gene in genes:
        roles = gene_roles(gene)
        prepared.append({
            "genome_id": gene["genome_id"],
            "cgc_id": gene["cgc_id"],
            "gene_id": gene["gene_id"],
            "contig_id": gene["contig_id"],
            "start": int(gene["gene_start"]) if gene["gene_start"] else None,
            "stop": int(gene["gene_stop"]) if gene["gene_stop"] else None,
            "length_bp": int(gene["gene_length_bp"]) if gene["gene_length_bp"] else None,
            "strand": gene["gene_strand"],
            # dbCAN's primary call, carried through as-is and labelled as such
            # in the interface. Never used for counting.
            "gene_type": gene["gene_type"],
            "n_annotations": int(gene["n_annotations"] or 0),
            "roles": roles,
            "cazyme_family": gene["cazyme_family"],
            "sulfatase_token": gene["sulfatase_token"],
            "annotation_raw": gene["annotation_raw"],
        })
    return prepared


# CAZy classes in a fixed order. All six are rendered even when empty: PL is
# scarce in this dataset (3 observations across 447), and a near-absence of
# polysaccharide lyases is an observation, not a reason to drop the column.
CAZY_CLASSES = ["GH", "GT", "CE", "PL", "AA", "CBM"]

CLASS_COLOURS = {
    "GH": "#2c7fb8", "GT": "#7fbc41", "CE": "#d95f0e",
    "PL": "#8073ac", "AA": "#c51b7d", "CBM": "#01665a",
}


def cazyme_tier(row: dict) -> Optional[str]:
    """
    Which evidence tier a CAZyme observation belongs to.

    consensus  — two or more of DIAMOND, HMMER and dbCAN-sub agree on the
                 family. This is dbCAN's own call.
    resolved   — a family was assigned, on one tool's evidence or more. A
                 superset of consensus.
    None       — the family could not be resolved at all; in neither tier.

    Derived here from cazyme_table rather than read from the matrices, so the
    tier control works from one canonical file regardless of which matrices a
    given run produced. The result is cross-checked against those matrices at
    generation time — see check_against_matrices().
    """
    if str(row.get("unclassified_family", "")).strip().lower() == "true":
        return None
    if str(row.get("consensus_call", "")).strip().lower() == "true":
        return "consensus"
    return "resolved"


def aggregate_cazymes(rows: List[dict]) -> dict:
    """
    Per-genome class counts and the genome x family matrix, for both tiers.

    `resolved` includes every classified observation; `consensus` includes only
    those where dbCAN's tools agreed. Consensus is therefore a subset, and the
    interface presents both so the difference is visible without a click.

    The difference can be large and uneven. Every figure the report displays is
    computed from the data in hand; the values below are recorded only as what
    was observed on the 2026-08 five-genome reference run, and are not assumed
    of any other dataset: 204 of 447 observations rested on a single tool, and
    the GH inflation ran 2.0x to 7.3x. A reader shown only one tier would have
    drawn a materially different comparative conclusion.
    """
    tiers = {"consensus": {}, "resolved": {}}
    classes = {"consensus": defaultdict(lambda: defaultdict(int)),
               "resolved": defaultdict(lambda: defaultdict(int))}
    families = {"consensus": defaultdict(lambda: defaultdict(int)),
                "resolved": defaultdict(lambda: defaultdict(int))}
    unclassified = defaultdict(int)

    for row in rows:
        genome = row["genome_id"]
        tier = cazyme_tier(row)
        if tier is None:
            unclassified[genome] += 1
            continue
        family = row.get("cazy_subfamily") or row.get("base_family") or ""
        cls = row.get("cazy_class") or ""
        # Resolved is the superset; a consensus observation is in both.
        for target in (["resolved", "consensus"] if tier == "consensus" else ["resolved"]):
            if cls:
                classes[target][genome][cls] += 1
            if family:
                families[target][genome][family] += 1

    genomes = sorted({r["genome_id"] for r in rows})
    for tier in ("consensus", "resolved"):
        tiers[tier] = {
            "classes": {g: {c: classes[tier][g].get(c, 0) for c in CAZY_CLASSES}
                        for g in genomes},
            "families": {g: dict(families[tier][g]) for g in genomes},
            "total": {g: sum(classes[tier][g].values()) for g in genomes},
        }

    all_families = {
        tier: sorted({f for g in genomes for f in tiers[tier]["families"][g]})
        for tier in ("consensus", "resolved")
    }

    # ONE absolute maximum, across BOTH tiers, so count-mode bar length is
    # comparable when the tier is toggled. Recomputing it per tier is what
    # allowed a 58 and a 100 to occupy the same width.
    global_max = max(
        [tiers[tier]["total"][g] for tier in ("consensus", "resolved") for g in genomes]
        or [1])

    classes_present = sorted({
        c for g in genomes for c in CAZY_CLASSES
        if tiers["resolved"]["classes"][g][c] > 0})

    class_totals = {
        c: sum(tiers["resolved"]["classes"][g][c] for g in genomes)
        for c in CAZY_CLASSES}

    return {
        "genomes": genomes,
        "tiers": tiers,
        "family_order": all_families,
        "unclassified": {g: unclassified.get(g, 0) for g in genomes},
        "global_max": global_max,
        "classes_present": classes_present,
        "class_totals": class_totals,
    }


# Sulfatase families, in the order the panel presents them. Derived from the
# canonical table at run time; this list only fixes the display order of the
# families the data actually contains.
SULFATASE_FAMILY_ORDER = ["S1", "S2", "S3", "S4"]

SULFATASE_COLOUR = "#c51b7d"      # the sulfatase role colour, unchanged
ISOLATED_COLOUR = "#9aa5ad"       # neutral, so clustered/isolated is not a hue pair


def aggregate_sulfatases(rows: List[dict], cgc_genes: List[dict]) -> dict:
    """
    Sulfatase observations, and their relationship to CAZyme gene clusters.

    NO EVIDENCE TIER. Sulfatases are presented as a single annotation layer.
    There is no consensus/resolved split for them, and none is invented — a
    sulfatase is not "high confidence" merely by appearing in this table.

    CLUSTERED vs ISOLATED is decided by the canonical join
    sulfatase_table.target_id -> cgc_gene_table.gene_id, never by comparing
    coordinates. A sulfatase whose gene is not a member of any cluster is
    ISOLATED, which is a normal and expected state: on the reference run only
    4.7% of sulfatases are clustered. Isolated observations are counted and
    displayed, never dropped.

    ENRICHMENT compares a token's share of the clustered set against its share
    of the isolated set. It is reported with BOTH raw counts attached, always,
    because at this sample size a ratio can rest on two observations against
    three — and a bare "13.7x" quoted later, when the dataset is larger, would
    carry an authority it never had.
    """
    clustered_genes = {}
    for row in cgc_genes:
        if str(row.get("is_sulfatase", "")).strip().lower() == "true":
            clustered_genes[(row["genome_id"], row["gene_id"])] = row["cgc_id"]

    genomes = sorted({r["genome_id"] for r in rows})
    observations = []
    for row in rows:
        key = (row["genome_id"], row["target_id"])
        observations.append({
            "genome_id": row["genome_id"],
            "gene_id": row["target_id"],
            "token": row.get("sulfatase_subfamily_token") or "",
            "family": row.get("sulfatase_family") or "",
            "subfamily_assigned": str(row.get("subfamily_assigned", "")).strip().lower() == "true",
            "evalue": row.get("evalue", ""),
            "coverage": row.get("coverage", ""),
            "database": row.get("database", ""),
            "source_tool": row.get("source_tool", ""),
            "cgc_id": clustered_genes.get(key, ""),
            "clustered": key in clustered_genes,
        })

    per_genome = {}
    for g in genomes:
        mine = [o for o in observations if o["genome_id"] == g]
        cl = [o for o in mine if o["clustered"]]
        per_genome[g] = {
            "total": len(mine),
            "clustered": len(cl),
            "isolated": len(mine) - len(cl),
            # Percentage of THIS genome's sulfatases that are clustered. The
            # denominator is the genome's own total, and is labelled as such
            # wherever the figure appears.
            "clustered_pct": round(100 * len(cl) / len(mine), 1) if mine else None,
            # Distinct tokens observed. NOT a diversity index: no Shannon, no
            # Simpson, no evenness. A count of distinct labels, called that.
            "token_richness": len({o["token"] for o in mine if o["token"]}),
            "tokens": Counter(o["token"] for o in mine if o["token"]),
        }

    inside = Counter(o["token"] for o in observations if o["clustered"] and o["token"])
    outside = Counter(o["token"] for o in observations if not o["clustered"] and o["token"])
    n_in = sum(inside.values())
    n_out = sum(outside.values())

    enrichment = []
    for token in sorted(set(inside) | set(outside)):
        i, o = inside.get(token, 0), outside.get(token, 0)
        share_in = i / n_in if n_in else 0
        share_out = o / n_out if n_out else 0
        enrichment.append({
            "token": token,
            "family": token.split("_")[0],
            "inside": i,
            "outside": o,
            # None where the token never occurs outside a cluster: a ratio with
            # a zero denominator is undefined, not infinite, and the interface
            # says "inside only" rather than printing a number.
            "ratio": round(share_in / share_out, 2) if share_out and share_in else None,
            "inside_only": i > 0 and o == 0,
            "outside_only": o > 0 and i == 0,
        })
    enrichment.sort(key=lambda e: (-e["inside"], -(e["ratio"] or 0), e["token"]))

    # For each subfamily found in clusters, WHICH CAZy families accompany it.
    #
    # This is the panel's substantive claim. An enrichment ratio says a
    # subfamily is over-represented in clusters; it does not say what those
    # clusters do. Pairing each subfamily with the CAZy families in its loci
    # turns "S1_7 is 7.9x enriched" into "S1_7 occurs beside glycoside
    # hydrolases acting on plant and algal polysaccharides, while the abundant
    # S1_8 occurs beside storage-glucan enzymes" — which is a statement about
    # biology rather than about counts.
    #
    # Reported as observed co-occurrence, nothing more. No substrate is
    # inferred, no pathway asserted, no functional score computed.
    cluster_members = defaultdict(list)
    for row in cgc_genes:
        cluster_members[(row["genome_id"], row["cgc_id"])].append(row)

    context = defaultdict(lambda: {"families": Counter(), "clusters": [],
                                   "n_cazyme": 0, "n_genes": 0})
    for obs in observations:
        if not obs["clustered"]:
            continue
        key = (obs["genome_id"], obs["cgc_id"])
        entry = context[obs["token"]]
        entry["clusters"].append(f'{obs["genome_id"]}/{obs["cgc_id"]}')
        for member in cluster_members.get(key, []):
            entry["n_genes"] += 1
            if str(member.get("is_cazyme", "")).strip().lower() == "true":
                entry["n_cazyme"] += 1
            for fam in (member.get("cazyme_family") or "").split(";"):
                if fam:
                    entry["families"][fam] += 1

    cazy_context = {
        token: {
            "families": [f for f, _ in entry["families"].most_common()],
            "family_counts": dict(entry["families"]),
            "n_clusters": len(entry["clusters"]),
            "clusters": entry["clusters"],
        }
        for token, entry in context.items()
    }

    families = Counter(o["family"] for o in observations if o["family"])
    families_clustered = Counter(o["family"] for o in observations
                                 if o["clustered"] and o["family"])

    # Clustering by FAMILY, so "no S3 or S4 sulfatase occurs in any cluster"
    # is a computed statement rather than something a reader must infer from
    # two pale columns at the edge of a heatmap.
    family_summary = []
    for fam in sorted(families, key=lambda f: (SULFATASE_FAMILY_ORDER.index(f)
                      if f in SULFATASE_FAMILY_ORDER else 99, f)):
        total_f = families[fam]
        cl_f = families_clustered.get(fam, 0)
        family_summary.append({
            "family": fam, "total": total_f, "clustered": cl_f,
            "pct": round(100 * cl_f / total_f, 1) if total_f else None,
        })

    tokens_present = sorted({o["token"] for o in observations if o["token"]},
                            key=lambda x: (SULFATASE_FAMILY_ORDER.index(x.split("_")[0])
                                           if x.split("_")[0] in SULFATASE_FAMILY_ORDER else 99,
                                           int(re.sub(r"\D", "", x.split("_")[-1]) or 0)
                                           if "_" in x else 0, x))

    evalues = [float(o["evalue"]) for o in observations
               if o["evalue"] not in ("", None)]

    return {
        "observations": observations,
        "genomes": genomes,
        "per_genome": per_genome,
        "enrichment": enrichment,
        "tokens": tokens_present,
        "families": dict(families),
        "families_clustered": {f: families_clustered.get(f, 0) for f in families},
        "family_summary": family_summary,
        "cazy_context": cazy_context,
        "token_totals": {tok: inside.get(tok, 0) + outside.get(tok, 0)
                         for tok in set(inside) | set(outside)},
        "total": len(observations),
        "clustered": n_in,
        "isolated": n_out,
        "clustered_pct": round(100 * n_in / len(observations), 1) if observations else None,
        "genomes_with_sulfatase": sum(1 for g in genomes if per_genome[g]["total"]),
        "worst_evalue": max(evalues) if evalues else None,
    }


def check_sulfatase_join(sulfatase: dict, cgc_genes: List[dict]) -> List[str]:
    """
    Every gene the CGC layer calls a sulfatase must be known to the sulfatase
    layer.

    This runs in one direction only, and the direction matters. A sulfatase
    that is NOT in any cluster is isolated — the normal case, 95% of them — and
    is not an error. But a cgc_gene_table row flagged is_sulfatase whose gene
    does not appear in sulfatase_table is a genuine disagreement between two
    evidence paths: dbCAN's CGC annotation asserting something the SulfAtlas
    search did not find.

    Checking the reverse, as an earlier specification proposed, would abort the
    report on 369 correct rows.
    """
    known = {(o["genome_id"], o["gene_id"]) for o in sulfatase["observations"]}
    notes = []
    for row in cgc_genes:
        if str(row.get("is_sulfatase", "")).strip().lower() != "true":
            continue
        key = (row["genome_id"], row["gene_id"])
        if key not in known:
            notes.append(
                f"{row['genome_id']}/{row['gene_id']} (cluster {row['cgc_id']}): "
                f"typed as a sulfatase in the CGC layer, absent from "
                f"sulfatase_table — annotation_raw={row.get('annotation_raw','')!r}")
    return notes


def check_internal_consistency(aggregate: dict, rows: List[dict]) -> List[str]:
    """
    The class bars and the family heatmap must describe the same observations.

    Both are built in one pass over cazyme_table, but by separate guards: the
    class count increments only when cazy_class is non-empty, the family count
    only when cazy_subfamily is. A row carrying one and not the other would
    enter one panel and not the other, and the two would disagree by a number
    nobody would notice — the heatmap row for a genome would simply not sum to
    its bar.

    So the reconciliation is checked rather than assumed, and a row missing
    either field is named.
    """
    notes = []

    for tier in ("consensus", "resolved"):
        for genome in aggregate["genomes"]:
            by_class = sum(aggregate["tiers"][tier]["classes"][genome].values())
            by_family = sum(aggregate["tiers"][tier]["families"][genome].values())
            if by_class != by_family:
                notes.append(
                    f"{tier}/{genome}: class totals sum to {by_class}, family "
                    f"totals to {by_family} — the bars and the heatmap would "
                    f"disagree")

    for row in rows:
        if cazyme_tier(row) is None:
            continue
        family = row.get("cazy_subfamily") or row.get("base_family") or ""
        cls = row.get("cazy_class") or ""
        if bool(family) != bool(cls):
            notes.append(
                f"{row.get('genome_id')}/{row.get('gene_id')}: "
                f"cazy_class={cls or 'EMPTY'}, family={family or 'EMPTY'} — a "
                f"classified observation must have both")

    return notes


def check_against_matrices(aggregate: dict, canonical: Path) -> List[str]:
    """
    Verify the derived tiers against the canonical matrices.

    The report computes its own family counts so the tier control does not
    depend on which matrices a run produced. That creates a second path to the
    same numbers, and a second path is a place for them to diverge. So they are
    compared here, and a disagreement is reported rather than rendered.
    """
    notes, skipped = [], []
    for tier, filename in [("consensus", "cazyme_matrix.tsv"),
                           ("resolved", "cazyme_matrix_resolved.tsv")]:
        path = canonical / filename
        if not path.is_file():
            # Not a disagreement: there was nothing to compare against. Said
            # separately so an absent matrix never reads as a mismatch.
            skipped.append(f"{filename} absent — {tier} tier not cross-checked")
            continue

        matrix = read_tsv(path)
        derived_tier = aggregate["tiers"][tier]["families"]

        # The genome universe must match exactly. A genome in one and not the
        # other is a discrepancy, not a filter.
        matrix_genomes = {r["genome_id"] for r in matrix}
        derived_genomes = set(derived_tier)
        for genome in sorted(matrix_genomes - derived_genomes):
            notes.append(f"{tier}: genome {genome} in matrix, absent from derived counts")
        for genome in sorted(derived_genomes - matrix_genomes):
            notes.append(f"{tier}: genome {genome} in derived counts, absent from matrix")

        # The family universe must match exactly, in both directions.
        matrix_families = {c for r in matrix for c in r if c != "genome_id"}
        derived_families = {f for fams in derived_tier.values() for f in fams}
        for family in sorted(matrix_families - derived_families):
            notes.append(f"{tier}: family {family} in matrix, absent from derived counts")
        for family in sorted(derived_families - matrix_families):
            notes.append(f"{tier}: family {family} in derived counts, absent from matrix")

        for row in matrix:
            genome = row["genome_id"]
            derived = derived_tier.get(genome, {})
            for family, value in row.items():
                if family == "genome_id":
                    continue
                observed = int(value) if value else 0
                if observed != derived.get(family, 0):
                    notes.append(
                        f"{tier}/{genome}/{family}: matrix {observed}, "
                        f"report {derived.get(family, 0)}")

    return notes, skipped


CSS = """
/* Design tokens taken from MultiQC's compiled default template, so an
   ArcheaFlow report sits beside a MultiQC report without looking like a
   different product. Values read from
   multiqc/templates/default/compiled/css/multiqc.min.css.

   What is NOT adopted: Bootstrap itself, its JS, and its grid. This report is
   a single self-contained file with no framework, and pulling in 200 KB of
   CSS to inherit eleven variables would trade that away. Only the tokens and
   a few structural patterns are borrowed. */
:root{
  --bs-body-bg:#fff;
  --bs-body-color:#212529;
  --bs-secondary-color:#212529bf;
  --bs-border-color:#dee2e6;
  --bs-tertiary-bg:#f8f9fa;
  --bs-emphasis-color:#000;
  --bs-info:#5bc0de;
  --bs-info-bg-subtle:#cff4fc;
  --bs-primary:#0d6efd;
  --bs-border-radius:.375rem;
  --bs-body-font-size:.85rem;
  --bs-font-sans-serif:system-ui,-apple-system,"Segoe UI",Roboto,
    "Helvetica Neue","Noto Sans","Liberation Sans",Arial,sans-serif;

  /* ArcheaFlow's own semantic colours. Deliberately not MultiQC's: these
     encode CAZy classes and annotation roles, and must stay categorical and
     colourblind-safe rather than following a UI palette. */
  --ink:var(--bs-body-color); --muted:var(--bs-secondary-color);
  --line:var(--bs-border-color); --bg:var(--bs-body-bg);
  --panel:var(--bs-tertiary-bg);

  /* Ocean palette. A single hue in five steps, from a deep slate used for
     headings and rules down to a pale wash for panel fills. One hue rather
     than a spread keeps the interface quiet, so the CAZy class colours — which
     carry meaning — remain the only saturated thing on the page. */
  --ocean-900:#1b3a4b;
  --ocean-700:#2c3e50;
  --ocean-500:#2c7fb8;
  --ocean-200:#cfe0ea;
  --ocean-100:#eaf2f7;
  --ocean-050:#f4f9fc;
  --accent:var(--ocean-500);
}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);
  font-family:var(--bs-font-sans-serif);font-size:var(--bs-body-font-size);
  line-height:1.5}
/* Flat, no gradient: the report's own style rule forbids decorative
   gradients, and a 1.5% tint buys nothing it costs. */
header{padding:1.9rem 2rem 1.35rem;border-bottom:3px solid var(--ocean-700);
  background:var(--ocean-050)}
h1{margin:0;font-size:2.15rem;font-weight:650;letter-spacing:-.6px;
  color:var(--ocean-900);line-height:1.15}
h1 em{font-style:normal;color:var(--ocean-500);font-weight:600}
.sub{color:var(--muted);margin-top:.35rem;font-size:.85rem}
main{padding:1.05rem 2rem 2.2rem;max-width:1640px;margin:0 auto}
section{margin-bottom:1.45rem;scroll-margin-top:54px}
h2{font-size:1.12rem;font-weight:650;margin:0 0 .3rem;display:flex;
  align-items:center;gap:.6rem;color:var(--ocean-900);
  padding:.32rem .55rem .38rem;border-left:5px solid var(--ocean-900);
  border-bottom:1px solid var(--ocean-200);background:var(--ocean-050);width:100%}
.note{color:var(--muted);font-size:.8rem;margin:0 0 .78rem;max-width:none;width:100%}

.badge{font-size:.62rem;font-weight:700;letter-spacing:.7px;padding:3px 7px;
  border-radius:var(--bs-border-radius);text-transform:uppercase}
.badge-annotation{background:#e7f0f7;color:#1a5a86;border:1px solid #b9d4e6}
.badge-context{background:#eef2e8;color:#4a6b23;border:1px solid #c9d9b4}
.badge-derived{background:#f3f0f7;color:#5b4a80;border:1px solid #d3c9e3}
.badge-prediction{background:#fdf0e3;color:#94530a;border:1px solid #f0d3ae}

/* Tables follow MultiQC's proportions: 0.9x body size, 30px rows, and a
   header underline drawn as an inset box-shadow rather than a border — the
   border does not travel with a sticky header, the shadow does. */
table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}
th{text-align:left;font-weight:600;padding:.45rem .6rem;cursor:pointer;
  user-select:none;white-space:nowrap;background:var(--ocean-100);
  color:var(--ocean-900);
  border-bottom:0;box-shadow:inset 0 -2px 0 0 var(--line);
  font-size:calc(var(--bs-body-font-size) * .9)}
th:hover{color:var(--accent)}
td{padding:.35rem .6rem;border-bottom:1px solid #f0f2f4;height:30px;
  font-size:calc(var(--bs-body-font-size) * .9)}
tbody tr{cursor:pointer}
tbody tr:hover{background:#f2f6f9}
tbody tr:focus-visible,.ccell:focus-visible,button:focus-visible,
a:focus-visible{outline:2px solid var(--accent);outline-offset:1px}
tbody tr.selected{background:#e7f0f7;box-shadow:inset 3px 0 0 var(--accent)}
.num,th.num{text-align:right}
.zero{color:#adb5bd}

.wrap{border:1px solid var(--line);border-radius:var(--bs-border-radius);
  overflow:auto;max-height:500px;width:100%}
.controls{display:flex;gap:.7rem;align-items:center;margin-bottom:.7rem;
  flex-wrap:wrap;font-size:.8rem}
input[type=search],select{font:inherit;font-size:.8rem;padding:.25rem .55rem;
  border:1px solid var(--line);border-radius:var(--bs-border-radius);background:#fff}
button{font:inherit;font-size:.8rem;padding:.25rem .65rem;border:1px solid var(--line);
  border-radius:var(--bs-border-radius);background:#fff;cursor:pointer}
button:hover{border-color:var(--accent);color:var(--accent)}


/* --- ArcheaFlow instrument shell and semantic visual hierarchy --- */
.report-nav{position:sticky;top:0;z-index:20;display:flex;gap:.2rem;flex-wrap:wrap;
  padding:.42rem 2rem;border-bottom:1px solid var(--line);background:rgba(255,255,255,.97);
  backdrop-filter:blur(6px)}
.report-nav a{padding:.25rem .55rem;border-radius:999px;color:var(--muted);font-size:.72rem;
  text-decoration:none}
.report-nav a:hover,.report-nav a:focus{background:var(--ocean-100);
  color:var(--ocean-900)}
.report-nav{border-bottom:1px solid var(--ocean-200)}
.kpi.primary{grid-template-columns:repeat(4,minmax(160px,1fr))}
.kpi.secondary{grid-template-columns:repeat(4,minmax(150px,1fr));margin-top:.35rem}
.kpi-strip-label{font-size:.68rem;text-transform:uppercase;letter-spacing:.55px;
  color:var(--muted);font-weight:700;margin:.25rem 0 .35rem}
/* Primary tiles carry the headline counts and take the stronger wash;
   secondary tiles are the evidence breakdown and stay lighter, so the
   hierarchy reads without a size difference. */
.kpi.primary div{background:var(--ocean-100);border-color:var(--ocean-200)}
/* Section tinting. The CAZyme instrument keeps the ocean wash; the sulfatase
   instrument takes a warm amber one, so a reader always knows which layer they
   are reading without checking the heading. The tint is on panels only —
   never on the data, where colour carries meaning. */
#sulfatase .kpi div{background:#fdeadb;border-color:#f3c396}
#sulfatase .kpi b{color:#a03c05}
#sulfatase .method{background:#fff6ee;border-left-color:#e2620a}
#sulfatase .tierbox{background:#fff6ee;border-left-color:#e2620a}
#sulfatase h2{color:#a03c05;border-bottom-color:#f3c396}
#sulfatase .subhead{color:#a03c05}
#sulfatase th{background:#fbdcc4;color:#7a2d04}
#sulfatase th.h-sul{background:#f7d7e6;color:#8a1152}
#sulfatase th.h-ctx{background:#dceee9;color:#0d4a3d}
#sulfatase .sulctx-head{color:#a03c05}
#sulfatase .famchip{background:#fff6ee;border-color:#f3c396}
.kpi.primary b{color:var(--ocean-900)}
.kpi.secondary div{background:var(--ocean-050);border-color:var(--ocean-200)}
.kpi.secondary b{color:var(--ocean-700)}
.kpi b.metric{font-size:1.55rem}
.kpi .kpi-help{display:block;margin-top:.14rem;color:var(--muted);font-size:.7rem}
table thead th.tbl-genome, table thead th.tbl-cluster, table thead th.tbl-coordinate{
  background:#e8f1f7;color:#245777;box-shadow:inset 0 -2px 0 #b9d4e5}
table thead th.tbl-cazyme{background:#e4f1f9;color:#1b5f88;box-shadow:inset 0 -2px 0 #b8d7e8}
table thead th.tbl-tc, table thead th.tbl-transporter{background:#edf5e7;color:#496f27;box-shadow:inset 0 -2px 0 #cadcb8}
table thead th.tbl-tf{background:#fff0df;color:#97510d;box-shadow:inset 0 -2px 0 #edcda8}
table thead th.tbl-stp{background:#f0edf7;color:#5f4c86;box-shadow:inset 0 -2px 0 #d3c8e4}
table thead th.tbl-sulfatase{background:#f8e8f1;color:#a21d62;box-shadow:inset 0 -2px 0 #e4bfd1}
table thead th.tbl-peptidase{background:#e5f1ef;color:#0b665d;box-shadow:inset 0 -2px 0 #bfd9d4}
table thead th.tbl-noann{background:#eff1f3;color:#626a72;box-shadow:inset 0 -2px 0 #d3d7da}
table thead th.tbl-gh{background:#e7f1f8;color:#245f86;box-shadow:inset 0 -2px 0 #bfd8e8}
table thead th.tbl-gt{background:#edf5e4;color:#4c7228;box-shadow:inset 0 -2px 0 #cddfba}
table thead th.tbl-ce{background:#fff0df;color:#9a520c;box-shadow:inset 0 -2px 0 #edcdaa}
table thead th.tbl-pl{background:#f1eef7;color:#5d4d82;box-shadow:inset 0 -2px 0 #d4cae4}
table thead th.tbl-aa{background:#f7e7ef;color:#9d2363;box-shadow:inset 0 -2px 0 #e3bfd1}
table thead th.tbl-cbm{background:#e4f1ef;color:#0b665d;box-shadow:inset 0 -2px 0 #bdd9d3}
.repertoire-grid{display:grid;grid-template-columns:minmax(0,1.35fr) minmax(360px,.8fr);gap:.85rem;align-items:stretch;width:100%}
.panel{border:1px solid var(--ocean-200);border-radius:var(--bs-border-radius);
  background:var(--ocean-050);padding:1rem}
.panel h3{margin:0 0 .25rem;font-size:.82rem;font-weight:650}
.panel-note{color:var(--muted);font-size:.72rem}
.source-strip{display:flex;gap:.5rem;flex-wrap:wrap;margin:.6rem 0 .9rem}
.source-chip{display:inline-flex;align-items:center;padding:.23rem .52rem;border:1px solid #b9d4e6;
  border-radius:999px;background:#eef6fb;color:#245f86;font-size:.68rem;font-weight:600}
.source-chip.muted{border-color:var(--line);background:#fafbfc;color:var(--muted)}
/* The locus panel spans the full content width. The SVG inside keeps its true
   scale — a 2 kb cluster stays small, which is the honest rendering — but the
   panel around it no longer stops halfway across the page as if the section
   itself were half-width. */
.hero-locus{border:1px solid var(--ocean-200);border-radius:var(--bs-border-radius);
  background:var(--ocean-050);padding:1rem;width:100%;min-width:0}
.hero-locus .locus{width:100%}
.hero-locus .locus svg{display:block;margin:0 auto}
.class-summary{display:grid;grid-template-columns:repeat(6,minmax(0,1fr));gap:.4rem;margin:.5rem 0 .75rem;width:100%}
.class-chip{border:1px solid var(--line);border-radius:5px;padding:.42rem .5rem;background:#fff}
.class-chip b{display:block;font-size:.78rem}
.class-chip span{color:var(--muted);font-size:.66rem}
.family-panel{padding:0;min-height:0}
.family-panel .wrap{border:0;min-height:0}

.kpi{display:grid;grid-template-columns:repeat(auto-fit,minmax(158px,1fr));
  gap:.7rem;margin-bottom:.5rem}
.kpi div{border:1px solid var(--ocean-200);border-radius:var(--bs-border-radius);
  padding:.75rem .9rem;background:var(--ocean-050)}
.kpi b{display:block;font-size:1.45rem;font-weight:500;letter-spacing:-.5px;
  font-variant-numeric:tabular-nums}
.kpi span{color:var(--muted);font-size:.72rem}

.ctl-head{font-size:.68rem;text-transform:uppercase;letter-spacing:.5px;
  color:var(--muted);font-weight:700;margin-bottom:.3rem}
.ctl-note{font-size:.72rem;color:var(--muted);margin-top:.35rem;max-width:340px;
  line-height:1.5}
/* One row per genome: label | bar | total, then a FIXED six-column
   annotation grid beneath. The grid is independent of segment widths, so a
   rare class cannot collide with its neighbour — proportional placement
   produced runs like "GHGT 20" and "CE 3PIAA 3C". */
.genomerow{display:grid;grid-template-columns:76px 1fr 42px;
  gap:.7rem;align-items:center;margin-bottom:.75rem}
.barlab{font-size:.75rem;color:var(--muted);text-align:right}
.bartrack{height:19px;display:flex;background:var(--panel);
  border-radius:calc(var(--bs-border-radius) * .5);overflow:hidden}
.seg{height:100%;transition:width .3s ease;cursor:default}
/* Totals sit in their own fixed column, so every one aligns vertically
   regardless of bar length. Never positioned by percentage offset. */
.barval{font-size:.75rem;color:var(--muted);font-variant-numeric:tabular-nums;
  text-align:right}

.ccells{grid-column:2;display:grid;
  grid-template-columns:repeat(6,minmax(0,1fr));gap:.35rem;margin-top:.3rem}
.ccell{font-size:.7rem;color:var(--ink);white-space:nowrap;overflow:hidden;
  text-overflow:ellipsis;border-left:1px solid var(--line);padding-left:.4rem}
.ccell:first-child{border-left:0;padding-left:0}
.ccell b{font-weight:600}
.ccell i.dot{width:7px;height:7px;border-radius:50%;display:inline-block;
  margin-right:4px;vertical-align:0}
/* An observed zero stays legible and stays labelled — it is a result, not a
   gap. Muted, never removed, never rewritten as NA or absent. */
.ccell.z{color:var(--muted)}
.ccell.z i.dot{opacity:.32}
.ccell i{font-style:normal;color:var(--muted)}

.subhead{font-size:.9rem;font-weight:600;color:var(--ocean-700);
  margin:1.1rem 0 .3rem}
.lifted{border:1px solid var(--ocean-200);border-radius:var(--bs-border-radius);
  background:#fff;padding:.55rem .7rem;margin-bottom:.6rem}
.lifted-lab{font-size:.72rem;font-weight:600;color:#c51b7d;margin-bottom:.35rem}
.lifted-lab span{font-weight:400;color:var(--muted)}
.lifted-row{display:flex;gap:1rem;flex-wrap:wrap;font-size:.72rem;color:var(--muted)}
.lifted-cell i{width:11px;height:11px;border-radius:2px;display:inline-block;
  margin-right:5px;vertical-align:-1px;border:1px solid rgba(0,0,0,.1)}
.heat-surface{background:#fff}
#sulfatase .heat-surface{background:#fff;border-color:#f3c396}
#sulheat,#heat{display:flex;justify-content:center;padding:.7rem}
#sulheat table,#heat table{margin:0 auto}
.famchip{display:inline-block;font-size:.72rem;color:var(--muted);
  background:var(--ocean-050);border:1px solid var(--ocean-200);
  border-radius:var(--bs-border-radius);padding:.25rem .6rem;margin:0 .4rem .4rem 0}
.famchip b{color:var(--ink)}
.mut{color:var(--muted)}
.up{color:#0b6b3a}.down{color:#94530a}
.sulctx{border:1px solid var(--ocean-200);border-left:5px solid #c51b7d;
  border-radius:var(--bs-border-radius);background:#fff;padding:.8rem 1rem;
  margin-bottom:.7rem}
.sulctx-head{font-size:.68rem;text-transform:uppercase;letter-spacing:.5px;
  color:#c51b7d;font-weight:700;margin-bottom:.5rem}
.sulctx-comp{font-size:.75rem;color:var(--ink);margin-top:.5rem}
.src-chip{display:inline-block;margin-top:.55rem;font-size:.7rem;
  background:#eaf2f7;border:1px solid #cfe0ea;color:#1b3a4b;
  padding:.2rem .5rem;border-radius:var(--bs-border-radius)}
th.h-gen{background:#e3eef6}th.h-sul{background:#f7e3ee}
th.h-tok{background:#efe9f6}th.h-ctx{background:#e3f1ef}
.caxis{display:grid;grid-template-columns:76px 1fr 42px;gap:.7rem;
  align-items:center;margin-top:.15rem}
.axistrack{position:relative;height:17px;border-top:1px solid var(--line)}
.tick{position:absolute;top:0;font-size:.64rem;color:var(--muted);
  transform:translateX(-50%);padding-top:5px;font-variant-numeric:tabular-nums}
.tick i{position:absolute;top:0;left:50%;width:1px;height:4px;
  background:var(--line)}

/* Below 780px the six cells would be a few characters wide, so the row
   scrolls rather than truncating a scientific value. */
@media(max-width:1100px){.repertoire-grid{grid-template-columns:1fr}.kpi.primary,.kpi.secondary{grid-template-columns:repeat(2,minmax(150px,1fr))}}
@media(max-width:720px){header{padding:1rem}main{padding:1rem}.report-nav{padding:.35rem .7rem;overflow-x:auto;flex-wrap:nowrap}.kpi.primary,.kpi.secondary{grid-template-columns:1fr 1fr}.class-summary{grid-template-columns:repeat(3,minmax(0,1fr))}}
@media (max-width:780px){
  .ccells{grid-template-columns:repeat(6,minmax(84px,1fr));
    overflow-x:auto;padding-bottom:3px}
}

.heat{border-collapse:separate;border-spacing:0;font-size:.68rem}
.heat th{background:none;border:none;box-shadow:none;padding:2px 4px;
  font-weight:600;cursor:default}
.heat tbody th{text-align:right;color:var(--muted);font-weight:500;
  white-space:nowrap;padding-right:.55rem;position:sticky;left:0;
  background:#fff;z-index:2}
.heat .hcorner{position:sticky;left:0;background:#fff;z-index:3}
/* A narrow spacer column between CAZy classes. Grouping gives the eye
   structure that an alphabetical run of rotated labels does not. */
.heat .hgap{width:9px;background:none;border:0;padding:0}
.heat .rot{height:82px;vertical-align:bottom;padding:0 0 3px}
.heat .rot span{writing-mode:vertical-rl;transform:rotate(180deg);
  font-size:.62rem;color:var(--muted);white-space:nowrap}
/* Cell text colour follows cell darkness. A fixed white was unreadable on the
   pale cells that make up most of a sparse matrix. */
.hc{width:27px;height:23px;border:1px solid #fff;text-align:center;color:#16323f;
  font-size:.6rem;font-variant-numeric:tabular-nums;background:var(--panel);
  cursor:default}
/* Zero: a hatched tint rather than blank, so "no observation" is visibly a
   reading and not a hole in the table. */
.hc.hz{background:repeating-linear-gradient(45deg,#f6f8f9,#f6f8f9 3px,#eef1f3 3px,#eef1f3 6px)}
.hc:hover{outline:2px solid var(--accent);outline-offset:-2px;position:relative;z-index:1}

/* MultiQC's section-comment pattern: a thick left border in an accent colour
   over a subtle tint. Used here for the panels that carry methodological
   statements, so they read as commentary rather than as data. */
.tierbox,.method{border:1px solid var(--ocean-700);border-left:6px solid #86bddb;
  background:#123b5d;border-radius:var(--bs-border-radius);padding:.82rem 1rem;
  font-size:.8rem;color:#eef6fb;margin-bottom:.75rem;width:100%;
  box-shadow:0 1px 0 rgba(0,0,0,.05)}
.tierbox b,.method b{color:#fff}
.tierbox code,.method code{color:#dbeef9;background:rgba(255,255,255,.10)}
.method{display:grid;grid-template-columns:repeat(auto-fit,minmax(255px,1fr));
  gap:.7rem 1.3rem;max-width:none;width:100%}
label.opt{font-size:.8rem;margin-right:.85rem;cursor:pointer}

.locus{border:1px solid var(--ocean-200);border-radius:var(--bs-border-radius);
  padding:1rem;background:#fff;overflow-x:auto}
.locus-meta{display:flex;gap:1.6rem;flex-wrap:wrap;margin-bottom:.8rem;font-size:.8rem}
.locus-meta div span{color:var(--muted);display:block;font-size:.68rem;
  text-transform:uppercase;letter-spacing:.4px}
.legend{display:flex;gap:.95rem;flex-wrap:wrap;margin-top:.8rem;font-size:.72rem;
  color:var(--muted);align-items:center}
.legend i{width:11px;height:11px;border-radius:2px;display:inline-block;
  margin-right:5px;vertical-align:-1px}
.empty{color:var(--muted);padding:2rem;text-align:center;font-size:.8rem}

.tip{position:fixed;background:#212529;color:#fff;padding:.55rem .7rem;
  border-radius:var(--bs-border-radius);font-size:.72rem;line-height:1.5;
  pointer-events:none;opacity:0;transition:opacity .1s;max-width:330px;z-index:50}
.tip b{color:#9fd0ea}
.tip .dual{color:#f4a3cd}

footer{border-top:1px solid var(--line);padding:1.25rem 2rem 2.5rem;
  font-size:.75rem;color:var(--muted)}
footer h3{font-size:.72rem;text-transform:uppercase;letter-spacing:.6px;
  color:var(--ink);margin:0 0 .55rem;font-weight:700}
.prov{display:grid;grid-template-columns:repeat(auto-fit,minmax(215px,1fr));
  gap:.8rem 1.6rem}
.prov div{border-left:2px solid var(--line);padding-left:.6rem}
.prov div span{margin-bottom:.1rem}
.prov div span{display:block;color:var(--ink);font-weight:600;word-break:break-all}
code{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:.72rem;
  background:var(--panel);padding:1px 4px;border-radius:3px}
details summary{cursor:pointer}
/* Sulfatase-only accessibility/contrast overrides. */
#sulfatase { color:#23313a }
#sulfatase .note, #sulfatase .panel-note, #sulfatase .ctl-note, #sulfatase .lifted-row, #sulfatase .mut { color:#43525d }
#sulfatase .kpi div { background:#eef5fa !important; border-color:#c9dce9 !important }
#sulfatase .kpi b { color:#173f5a !important }
#sulfatase .method, #sulfatase .tierbox { background:#123b5d !important; color:#eef6fb !important; border-color:#214f70 !important }
#sulfatase .method b, #sulfatase .tierbox b { color:#fff !important }
#sulfatase .method code, #sulfatase .tierbox code { color:#e4f3fb !important; background:rgba(255,255,255,.10) !important }
#sulfatase h2, #sulfatase .subhead, #sulfatase .sulctx-head { color:#174f73 !important }
#sulfatase th.h-gen { background:#dfeef7 !important; color:#174f73 !important }
#sulfatase th.h-sul { background:#f3d8e7 !important; color:#8a1450 !important }
#sulfatase th.h-tok { background:#e9e3f3 !important; color:#5a477c !important }
#sulfatase th.h-ctx { background:#dceee9 !important; color:#0d4a3d !important }
#sulfatase .famchip { background:#edf5fa !important; border-color:#c9dce9 !important; color:#34515f !important }
#sulfatase .src-chip { background:#e6f3fb !important; border-color:#b8d4e6 !important; color:#174f73 !important }
#sulfatase .lifted { background:#fff !important; border-color:#c9dce9 !important }
#sulfatase .sulctx { background:#fff !important; border-color:#bfd6e5 !important; border-left-color:#c51b7d !important }
#sulfatase .heat-surface { background:#fff !important; border-color:#c9dce9 !important }
#sulfatase .hc { color:#18343f !important; border-color:#fdfdfd !important }
#sulfatase .hc.hz { color:#4b5962 !important }
#sulfatase tbody tr:hover { background:#eef6fb !important }
#sulfatase tbody tr.selected { background:#e3f1f9 !important; box-shadow:inset 3px 0 0 #2c7fb8 !important }
#sulfatase .legend { color:#43525d !important }
#sulfatase .empty { color:#43525d !important; background:#f7fafc }

"""

JS = r"""
const G = REPORT_DATA;
const PX_PER_KB = G.scale.px_per_kb;
const COL = G.scale.colours, LBL = G.scale.labels;
// Open on a real locus: a reader landing on 85 rows and a placeholder has to
// discover the table is clickable.
let selected = G.clusters.length
  ? G.clusters[0].genome_id + '|' + G.clusters[0].cgc_id : null;
let sortKey = 'genome_id', sortAsc = true;
let pxPerKb = G.scale.px_per_kb;

const tip = document.createElement('div');
tip.className = 'tip'; document.body.appendChild(tip);

function showTip(e, html){
  tip.innerHTML = html; tip.style.opacity = 1;
  const r = tip.getBoundingClientRect();
  let x = e.clientX + 14, y = e.clientY + 14;
  if (x + r.width > innerWidth - 10) x = e.clientX - r.width - 14;
  if (y + r.height > innerHeight - 10) y = e.clientY - r.height - 14;
  tip.style.left = x + 'px'; tip.style.top = y + 'px';
}
const hideTip = () => tip.style.opacity = 0;

// Search spans the cluster's fields AND its member genes, because the real
// use case is "find that sulfatase", not "find that cluster".
const blobCache = {};
function searchBlob(c){
  const key = c.genome_id + '|' + c.cgc_id;
  if (!blobCache[key]){
    const m = G.genes.filter(g => g.genome_id === c.genome_id && g.cgc_id === c.cgc_id);
    blobCache[key] = [c.genome_id, c.cgc_id, c.contig_id,
      c.cazyme_families.join(' '), c.sulfatase_tokens.join(' '),
      m.map(g => g.gene_id).join(' '), m.map(g => g.gene_type).join(' '),
      m.map(g => g.roles.join(' ')).join(' '),
      m.map(g => g.annotation_raw).join(' ')].join(' ').toLowerCase();
  }
  return blobCache[key];
}

function fmt(n){ return n === null || n === undefined ? '—' : n.toLocaleString(); }
function cell(n){ return n === 0 ? '<td class="num zero">0</td>' : '<td class="num">'+fmt(n)+'</td>'; }

function renderTable(){
  const q = document.getElementById('q').value.toLowerCase();
  const gf = document.getElementById('gf').value;
  let rows = G.clusters.filter(c =>
    (!gf || c.genome_id === gf) &&
    (!q || searchBlob(c).includes(q)));

  rows.sort((a,b) => {
    let x = a[sortKey], y = b[sortKey];
    if (typeof x === 'string') return sortAsc ? x.localeCompare(y) : y.localeCompare(x);
    return sortAsc ? (x||0)-(y||0) : (y||0)-(x||0);
  });

  document.getElementById('tbody').innerHTML = rows.map(c => `
    <tr data-key="${c.genome_id}|${c.cgc_id}"
        class="${selected === c.genome_id+'|'+c.cgc_id ? 'selected':''}">
      <td>${c.genome_id}</td><td><b>${c.cgc_id}</b></td>
      <td>${c.contig_id}</td>
      ${cell(c.start)}${cell(c.end)}${cell(c.span_bp)}${cell(c.n_genes)}
      ${cell(c.n_cazyme)}${cell(c.n_transporter)}${cell(c.n_tf)}${cell(c.n_stp)}
      ${cell(c.n_sulfatase)}${cell(c.n_peptidase)}${cell(c.n_untyped)}
    </tr>`).join('');

  document.getElementById('count').textContent =
    rows.length + ' of ' + G.clusters.length + ' clusters';

  document.querySelectorAll('#tbody tr').forEach(tr =>
    tr.onclick = () => { selected = tr.dataset.key; renderTable(); renderLocus(); });
}

function arrow(x, w, cy, strand){
  // Tip length is capped at the gene's own width, so a short gene stays a stub
  // rather than becoming a pure triangle — which would read as a different glyph.
  const b = G.scale.body/2, t = G.scale.tip/2;
  // The tip may take at most 45% of the gene, so a short gene keeps a visible
  // body instead of collapsing into a pure triangle. Capping at the full width
  // — the previous behaviour — made every gene under ~18 px read as a bare
  // arrowhead, which looked like a rendering fault and hid the gene's extent.
  const tipLen = Math.min(G.scale.tip_len, w * 0.45);
  if (strand === '-'){
    return `${x},${cy} ${x+tipLen},${cy-t} ${x+tipLen},${cy-b} ${x+w},${cy-b} `+
           `${x+w},${cy+b} ${x+tipLen},${cy+b} ${x+tipLen},${cy+t}`;
  }
  return `${x},${cy-b} ${x+w-tipLen},${cy-b} ${x+w-tipLen},${cy-t} ${x+w},${cy} `+
         `${x+w-tipLen},${cy+t} ${x+w-tipLen},${cy+b} ${x},${cy+b}`;
}

function renderLocus(){
  const host = document.getElementById('locus');
  if (!selected){
    host.innerHTML = '<div class="empty">Select a cluster above to view its genomic neighbourhood.</div>';
    return;
  }
  const [genome, cgc] = selected.split('|');
  const c = G.clusters.find(x => x.genome_id === genome && x.cgc_id === cgc);
  if (!c) {
    host.innerHTML = '<div class="empty">Selected cluster is no longer available under the current filter.</div>';
    return;
  }
  const genes = G.genes.filter(g => g.genome_id === genome && g.cgc_id === cgc)
                       .sort((a,b) => a.start - b.start);

  // Constant scale: the drawn width follows the real span, so an 8 kb cluster
  // is visibly shorter than a 37 kb one (clinker/clustermap.js convention).
  // True scale, no floor. Short loci are genuinely short; the zoom control
  // changes the stated scale explicitly rather than silently.
  const span = Math.max(Number(c.span_bp) || 0, 1);
  const trackW = (span / 1000) * pxPerKb;
  const W = trackW + G.scale.margin_l + G.scale.margin_r;
  const H = 132, cy = 74;
  const toX = bp => G.scale.margin_l + ((bp - c.start) / span) * trackW;

  let svg = `<svg viewBox="0 0 ${W} ${H}" width="${W}" height="${H}"
                  font-family="inherit" role="img">`;
  svg += `<line x1="${G.scale.margin_l}" y1="${cy}" x2="${G.scale.margin_l+trackW}"
                y2="${cy}" stroke="#c8ced4" stroke-width="1.5"/>`;

  // Coordinate ruler. The tick COUNT follows the track width: a genomic
  // coordinate is 7-9 digits wide, so five labels on a 140 px track overlap
  // into an unreadable smear. Roughly 78 px per label, floor of two (the
  // endpoints), ceiling of six.
  const nTicks = Math.max(2, Math.min(6, Math.floor(trackW / 78)));
  for (let i = 0; i < nTicks; i++){
    const bp = Math.round(c.start + (c.span_bp-1) * i/(nTicks-1)), x = toX(bp);
    svg += `<line x1="${x}" y1="30" x2="${x}" y2="36" stroke="#aab2ba"/>`;
    svg += `<text x="${x}" y="24" font-size="9.5" fill="#7b848d"
                  text-anchor="${i===0?'start':i===nTicks-1?'end':'middle'}"
                  >${bp.toLocaleString()}</text>`;
  }
  svg += `<text x="6" y="${cy+4}" font-size="10.5" fill="#5b6570">${c.contig_id}</text>`;

  let atFloor = 0;
  genes.forEach((g, i) => {
    const x = toX(g.start);
    // A floor of 6 px, so a very short gene remains clickable and visible.
    // This is a bounded, uniform distortion applied per GENE, unlike the
    // former 420 px track floor which distorted whole clusters by varying
    // amounts. Genes drawn at the floor are marked in the legend.
    const trueW = toX(g.stop) - x;
    const w = Math.max(6, trueW);
    if (trueW < 6) atFloor++;
    const primary = g.roles[0];
    const extra = g.roles.slice(1);
    svg += `<polygon points="${arrow(x, w, cy, g.strand)}"
              fill="${COL[primary]}"
              stroke="${extra.length ? 'rgba(0,0,0,.5)' : 'rgba(0,0,0,.22)'}"
              stroke-width="${extra.length ? 1.8 : 1}"
              data-i="${i}" class="gene" style="cursor:pointer"/>`;
    // One chip per ADDITIONAL role. The previous design encoded a single
    // secondary role as a border colour, which silently dropped the third role
    // of a gene such as NZ_CP039141.1_231 on the reference run, which carries
    // CAZyme + sulfatase + transporter, while
    // the report claimed multi-annotation genes stay visible. Chips scale to
    // any number of roles without a glyph per combination.
    // Selection halo. The magenta role colour is kept — magenta means
    // sulfatase, deep blue means selected — so the two carry different
    // information and neither replaces the other. A caret above provides a
    // non-colour indicator.
    if (typeof sulSelected !== 'undefined' && sulSelected === g.gene_id){
      svg += `<polygon points="${arrow(x, w, cy, g.strand)}" fill="none"
                stroke="#1b3a4b" stroke-width="3.5" stroke-linejoin="round"/>`;
      svg += `<path d="M${x + w/2 - 5},${cy - 32} L${x + w/2},${cy - 38} `+
             `L${x + w/2 + 5},${cy - 32} Z" fill="#1b3a4b"/>`;
      svg += `<text x="${x + w/2}" y="${cy - 42}" font-size="9" fill="#1b3a4b"
                text-anchor="middle" font-weight="600">selected</text>`;
    }
    extra.forEach((role, k) => {
      const cxc = x + w/2 + (k - (extra.length-1)/2) * 11;
      svg += `<circle cx="${cxc}" cy="${cy - 21}" r="4.2"
                fill="${COL[role]}" stroke="#fff" stroke-width="1.3"
                data-i="${i}" class="gene" style="cursor:pointer"/>`;
    });
    if (extra.length){
      svg += `<line x1="${x + w/2}" y1="${cy - 16}" x2="${x + w/2}" y2="${cy - 10}"
                stroke="#9aa2aa" stroke-width="1"/>`;
    }
    const label = g.cazyme_family || g.sulfatase_token || '';
    if (label && w > 26){
      svg += `<text x="${x + w/2}" y="${cy + 34}" font-size="9.5" fill="#5b6570"
                    text-anchor="middle">${label.split(';')[0]}</text>`;
    }
  });
  svg += '</svg>';

  host.innerHTML = `
    <div class="locus-meta">
      <div><span>Genome</span>${c.genome_id}</div>
      <div><span>Cluster</span>${c.cgc_id}</div>
      <div><span>Contig</span>${c.contig_id}</div>
      <div><span>Coordinates</span>${fmt(c.start)}–${fmt(c.end)}</div>
      <div><span>Span</span>${fmt(c.span_bp)} bp</div>
      <div><span>Genes</span>${c.n_genes}</div>
      <div><span>Scale</span>${pxPerKb} px / kb${pxPerKb !== G.scale.px_per_kb
        ? ' <b style="color:#94530a">(zoomed)</b>' : ''}</div>
    </div>${svg}
    <div class="legend">${Object.keys(COL).map(k =>
      `<span><i style="background:${COL[k]}"></i>${LBL[k]}</span>`).join('')}
      <span style="margin-left:8px">● one dot above a gene per ADDITIONAL annotation
        it carries</span>
      ${atFloor ? '<span style="margin-left:8px;color:#94530a">'+atFloor+
        ' gene(s) drawn at the 6 px minimum width</span>' : ''}
    </div>`;

  host.querySelectorAll('.gene').forEach(el => {
    const g = genes[+el.dataset.i];
    el.onmousemove = e => showTip(e, `
      <b>${g.gene_id}</b><br>
      ${fmt(g.start)}–${fmt(g.stop)} (${fmt(g.length_bp)} bp), strand ${g.strand}<br>
      dbCAN gene_type: ${g.gene_type || '<i>not typed</i>'}<br>
      roles: ${g.roles.map(r => LBL[r]).join(' + ')}
      ${g.n_annotations > 1 ? '<br><span class="dual">carries '+g.n_annotations+' annotations</span>' : ''}
      ${g.cazyme_family ? '<br>CAZy family: '+g.cazyme_family : ''}
      ${g.sulfatase_token ? '<br>Sulfatase: '+g.sulfatase_token : ''}
      ${g.annotation_raw ? '<br><br><span style="display:block;padding:6px 8px;border-radius:4px;background:#eaf4fb;color:#174f73;border:1px solid #c7ddec;font-family:ui-monospace,SFMono-Regular,Menlo,monospace">Source annotation: '+g.annotation_raw+'</span>' : ''}`);
    el.onmouseleave = hideTip;
  });
}


// ---------------------------------------------------------------- CAZyme
let tier = 'consensus';       // conservative default; resolved shown alongside
let display = 'count';        // count | proportion — independent of tier
let heatMode = 'count';
let minPrev = 1;

function tierData(){ return G.cazyme.tiers[tier]; }

function renderGenomeSummary(){
  const rows = G.cazyme.genomes.map(g => {
    const con = G.cazyme.tiers.consensus, res = G.cazyme.tiers.resolved;
    const clusters = G.clusters.filter(c => c.genome_id === g);
    const sulf = clusters.reduce((s,c) => s + c.n_sulfatase, 0);
    return `<tr data-g="${g}">
      <td><b>${g}</b></td>
      <td class="num">${con.total[g]}</td>
      <td class="num">${res.total[g]}</td>
      <td class="num">${con.total[g] === 0 ? '—' : (res.total[g]/con.total[g]).toFixed(1)+'×'}</td>
      <td class="num">${G.cazyme.unclassified[g]}</td>
      <td class="num">${clusters.length}</td>
      <td class="num">${sulf}</td>
    </tr>`;
  }).join('');
  document.getElementById('gsum').innerHTML = rows;
  document.querySelectorAll('#gsum tr').forEach(tr => tr.onclick = () => {
    document.getElementById('gf').value = tr.dataset.g;
    selected = null; renderTable(); renderLocus();
    document.getElementById('atlas').scrollIntoView({behavior:'smooth'});
  });
}

function renderClassBars(){
  const d = tierData();

  // COUNT MODE uses ONE fixed absolute scale computed across BOTH tiers and
  // never recalculated on toggle. Rescaling per tier let a consensus total of
  // 58 and a resolved total of 100 both fill the track, hiding the very
  // expansion the tier control exists to show.
  //
  // PROPORTION MODE answers a different question — composition, not magnitude
  // — so each genome normalises to 100% and the shared scale does not apply.
  const denomFor = g => display === 'count' ? G.cazyme.global_max : (d.total[g] || 1);

  document.getElementById('cbars').innerHTML = G.cazyme.genomes.map(g => {
    const total = d.total[g];
    const denom = denomFor(g);

    const segs = G.scale.cazy_classes.map(c => {
      const n = d.classes[g][c];
      // A zero class gets NO segment. It is still reported in the annotation
      // row below, because an observed zero is a result.
      if (!n) return '';
      const pct = total ? (100*n/total) : 0;
      return `<div class="seg" style="width:${100*n/denom}%;background:${G.scale.class_colours[c]}"
                data-g="${g}" data-c="${c}" data-n="${n}" data-p="${pct.toFixed(2)}"></div>`;
    }).join('');

    // FIXED six-column annotation row, one cell per class, in the canonical
    // order. Deliberately NOT positioned by segment width: proportional
    // placement collided the labels of small classes into unreadable runs such
    // as "GHGT 20" and "CE 3PIAA 3C". A cell's width is now independent of its
    // value, so no label can overlap another however rare the class.
    const cells = G.scale.cazy_classes.map(c => {
      const n = d.classes[g][c];
      const pct = total ? (100*n/total).toFixed(1) : '0.0';
      const suffix = display === 'proportion' ? ` <i>(${pct}%)</i>` : '';
      return `<span class="ccell${n ? '' : ' z'}"
                title="${g} · ${c} · ${n} observation(s) · ${pct}% · ${tier}">
                <i class="dot" style="background:${G.scale.class_colours[c]}"></i>
                <b>${c}</b> ${n}${suffix}</span>`;
    }).join('');

    return `<div class="genomerow">
      <span class="barlab">${g}</span>
      <div class="bartrack">${segs}</div>
      <span class="barval">${total}</span>
      <div class="ccells">${cells}</div>
    </div>`;
  }).join('');

  // Shared count axis, COUNT MODE ONLY. Ticks come from the same global
  // maximum the bars use, so the axis does not move when the tier changes —
  // which is what makes the two tiers comparable by length. Omitted in
  // proportion mode, where an absolute axis would be a false claim.
  const axis = document.getElementById('caxis');
  if (display === 'count'){
    const max = G.cazyme.global_max;
    const step = Math.pow(10, Math.floor(Math.log10(max/4)));
    const tick = [1,2,2.5,5,10].map(m => m*step).find(v => max/v <= 5) || step*10;
    let marks = '';
    for (let v = 0; v <= max; v += tick){
      marks += `<span class="tick" style="left:${100*v/max}%"><i></i>${v}</span>`;
    }
    axis.innerHTML = `<span class="barlab"></span>
      <div class="axistrack">${marks}</div><span class="barval"></span>`;
    axis.style.display = '';
  } else {
    axis.style.display = 'none';
  }

  document.getElementById('axisnote').textContent = display === 'count'
    ? 'Absolute scale, fixed at ' + G.cazyme.global_max +
      ' observations across both tiers — bar length is comparable between tiers.'
    : 'Each genome normalised to 100% — composition only, not magnitude. '
      + 'Annotation cells keep the absolute count.';

  document.getElementById('tierstate').textContent =
    (tier === 'consensus' ? 'Consensus' : 'Resolved') + ' · ' +
    G.cazyme.genomes.reduce((s,g) => s + d.total[g], 0) + ' observations';

  document.querySelectorAll('#cbars .seg').forEach(el => {
    el.onmousemove = e => showTip(e,
      `<b>${el.dataset.g}</b><br>${el.dataset.c}<br>` +
      `${el.dataset.n} observation(s)<br>${el.dataset.p}% of genome<br>` +
      `${tier === 'consensus' ? 'Consensus' : 'Resolved'} tier`);
    el.onmouseleave = hideTip;
  });
}

function renderHeatmap(){
  const d = tierData();
  const fams = G.cazyme.family_order[tier].filter(f =>
    G.cazyme.genomes.filter(g => (d.families[g][f]||0) > 0).length >= minPrev);
  const max = Math.max(1, ...fams.flatMap(f => G.cazyme.genomes.map(g => d.families[g][f]||0)));

  // Families grouped by CAZy class, in the canonical order, with a spacer
  // between groups. An alphabetical run of 46 rotated labels gives a reader no
  // structure to hold on to; grouping means GH sits with GH and the eye can
  // find a class before finding a family.
  const cls = f => (f.match(/^[A-Z]+/) || ['?'])[0];
  const order = G.scale.cazy_classes;
  fams.sort((a, b) => {
    const ia = order.indexOf(cls(a)), ib = order.indexOf(cls(b));
    if (ia !== ib) return (ia < 0 ? 99 : ia) - (ib < 0 ? 99 : ib);
    // Numeric within a class, so GH13 precedes GH109 rather than following it.
    const na = parseInt(a.replace(/^[A-Z]+/, ''), 10) || 0;
    const nb = parseInt(b.replace(/^[A-Z]+/, ''), 10) || 0;
    return na - nb || a.localeCompare(b);
  });

  let head = '<tr><th class="hcorner"></th>';
  let prev = null;
  fams.forEach(f => {
    const c = cls(f);
    if (prev !== null && c !== prev) head += '<th class="hgap"></th>';
    head += `<th class="rot hcls-${c}"><span>${f}</span></th>`;
    prev = c;
  });
  head += '</tr>';

  let body = '';
  G.cazyme.genomes.forEach(g => {
    body += `<tr><th>${g}</th>`;
    prev = null;
    fams.forEach(f => {
      const c = cls(f);
      if (prev !== null && c !== prev) body += '<td class="hgap"></td>';
      const n = d.families[g][f] || 0;
      const pct = ((100*n/max)).toFixed(0);
      if (!n){
        // An observed zero is left empty but still hoverable, and reads as zero
        // rather than as a missing measurement.
        body += `<td class="hc hz" title="${g} · ${f} · 0 observations · ${tier} tier"></td>`;
      } else {
        const a = heatMode === 'presence' ? .8 : .2 + .78*(n/max);
        body += `<td class="hc" style="background:rgba(44,127,184,${a});color:${
          a > .55 ? '#fff' : '#16323f'}"
          title="${g} · ${f} · ${n} observation(s) · ${pct}% of the busiest cell · ${tier} tier"
          >${heatMode === 'count' ? n : ''}</td>`;
      }
      prev = c;
    });
    body += '</tr>';
  });

  document.getElementById('heat').innerHTML =
    `<table class="heat"><thead>${head}</thead><tbody>${body}</tbody></table>`;

  const byClass = {};
  fams.forEach(f => { byClass[cls(f)] = (byClass[cls(f)] || 0) + 1; });
  // The bars above count OBSERVATIONS; this line counts FAMILIES. Both would
  // otherwise render as "GH 24" and "GH 23" inches apart, which invites the
  // reader to compare two different quantities. The unit is therefore named
  // in the line itself and repeated on each chip's tooltip.
  document.getElementById('hcount').innerHTML =
    `<b>${fams.length}</b> distinct families shown at <b>${tier}</b> tier, ` +
    `present in ≥${minPrev} genome(s) · families per class: ` +
    order.filter(c => byClass[c])
      .map(c => `<span title="${byClass[c]} distinct ${c} families are shown — `
        + `not the number of ${c} observations, which is in the bars above"`
        + ` style="color:${G.scale.class_colours[c]}">■</span> ${c} ${byClass[c]}`)
      .join('  ');
}

function renderCazyme(){ renderGenomeSummary(); renderClassBars(); renderHeatmap(); }

document.querySelectorAll('[name=tier]').forEach(r => r.onchange = e => {
  tier = e.target.value; renderCazyme();
});
document.querySelectorAll('[name=hmode]').forEach(r => r.onchange = e => {
  heatMode = e.target.value; renderHeatmap();
});
document.querySelectorAll('[name=display]').forEach(r => r.onchange = e => {
  display = e.target.value; renderClassBars();
});
document.getElementById('prev').oninput = e => {
  minPrev = +e.target.value;
  document.getElementById('prevlab').textContent = minPrev;
  renderHeatmap();
};


// ------------------------------------------------------------- sulfatase
const SU = G.sulfatase;
let sulSelected = null;

function renderSulDistribution(){
  // Clustered vs isolated per genome, on one shared scale so the genomes are
  // comparable by length. Colour is not the only carrier: each row states the
  // counts and the percentage, and the legend uses filled/hollow marks.
  const max = Math.max(1, ...SU.genomes.map(g => SU.per_genome[g].total));
  document.getElementById('suldist').innerHTML = SU.genomes.map(g => {
    const d = SU.per_genome[g];
    const cw = 100 * d.clustered / max, iw = 100 * d.isolated / max;
    return `<div class="genomerow" style="grid-template-columns:76px 1fr 150px">
      <span class="barlab">${g}</span>
      <div class="bartrack">
        <div class="seg" style="width:${cw}%;background:${SU.colours.clustered}"
             title="${g} · ${d.clustered} clustered · in a CAZyme gene cluster"></div>
        <div class="seg" style="width:${iw}%;background:${SU.colours.isolated}"
             title="${g} · ${d.isolated} isolated · not in any cluster"></div>
      </div>
      <span style="font-size:.72rem;color:var(--muted)"
            title="${d.clustered} clustered · ${d.isolated} isolated">
        <b style="color:var(--ink)">${d.total}</b> ·
        <b style="color:${SU.colours.clustered}">${d.clustered_pct}%</b> clustered
      </span></div>`;
  }).join('');
}

function renderSulEnrichment(){
  // Every ratio carries its two raw counts. At this sample size a ratio can
  // rest on 2 against 3, and a bare multiplier quoted later would carry an
  // authority it never had.
  const rows = SU.enrichment.filter(e => e.inside > 0).map(e => {
    const ratio = e.inside_only
      ? '<span class="mut">inside only</span>'
      : (e.ratio >= 1.5 ? `<b class="up">${e.ratio}×</b>`
         : e.ratio <= 0.67 ? `<b class="down">${e.ratio}×</b>`
         : `${e.ratio}×`);
    const ctx = SU.cazy_context[e.token];
    // The CAZy families accompanying this subfamily in its clusters. Observed
    // co-occurrence only: no substrate inferred, no pathway asserted.
    const fams = ctx && ctx.families.length
      ? ctx.families.slice(0, 6).join(', ') +
        (ctx.families.length > 6 ? ` +${ctx.families.length - 6}` : '')
      : '<span class="mut">none annotated</span>';
    return `<tr><td><b>${e.token}</b></td>
      <td class="num">${e.inside}</td><td class="num">${e.outside}</td>
      <td class="num">${ratio}</td>
      <td class="mut" style="font-size:.68rem">${e.inside} of ${SU.clustered} clustered ·
        ${e.outside} of ${SU.isolated} isolated</td>
      <td style="font-size:.7rem" title="CAZy families observed in the ${
        ctx ? ctx.n_clusters : 0} cluster(s) containing this subfamily. Co-occurrence
        as observed; no substrate is inferred.">${fams}</td></tr>`;
  }).join('');
  document.getElementById('sulenrich').innerHTML = rows;
}

function renderSulHeatmap(){
  const fam = k => k.split('_')[0];
  const totals = SU.token_totals;

  // A single subfamily can hold an order of magnitude more copies than the
  // rest — S1_8 at 26-40 against thirty subfamilies at 1-3. Scaling the grid to
  // that maximum leaves everything else near-white, so the panel says only
  // "S1_8 is common" and the variation in the tail, which is where the
  // comparative signal lives, becomes invisible.
  //
  // The dominant subfamily is therefore lifted into its own row above the grid
  // with its own scale, and the grid is scaled to what remains. Nothing is
  // hidden: the lifted row shows the same counts, and the threshold is stated.
  const sorted = [...SU.tokens].sort((a, b) =>
    (totals[b] || 0) - (totals[a] || 0) || a.localeCompare(b));
  const top = sorted[0];
  const rest = sorted.slice(1);
  const restMax = Math.max(1, ...rest.map(k => Math.max(
    ...SU.genomes.map(g => SU.per_genome[g].tokens[k] || 0))));
  const topMax = Math.max(1, ...SU.genomes.map(g => SU.per_genome[g].tokens[top] || 0));
  const lifted = (totals[top] || 0) > 3 * restMax;
  const grid = lifted ? rest : sorted;

  // Ordered by total abundance rather than catalogue number, so the row reads
  // as a distribution instead of an index. Family membership is kept as a
  // grouping band beneath the labels.
  let head = '<tr><th class="hcorner"></th>';
  grid.forEach(k => {
    head += `<th class="rot" title="${k} · family ${fam(k)} · ${totals[k]} observations"
      ><span>${k}</span></th>`;
  });
  head += '<th class="hgap"></th><th class="rot"><span>distinct subfamilies</span></th></tr>';

  let body = '';
  SU.genomes.forEach(g => {
    const d = SU.per_genome[g];
    body += `<tr><th>${g}</th>`;
    grid.forEach(k => {
      const n = d.tokens[k] || 0;
      body += n
        ? (() => {
            const a = Math.min(1, .22 + .76*(n/restMax));
            return `<td class="hc" style="background:rgba(197,27,125,${a});color:${
              a > .55 ? '#fff' : '#16323f'}"
              title="${g} · ${k} · ${n} observation(s) · family ${fam(k)}">${n}</td>`;
          })()
        : `<td class="hc hz" title="${g} · ${k} · 0 observations"></td>`;
    });
    body += `<td class="hgap"></td><td class="hc" style="background:#eef2f5;color:var(--ink)"
      title="${g} · ${d.token_richness} distinct subfamilies — a count of labels, not a diversity index"
      >${d.token_richness}</td></tr>`;
  });

  let liftedHtml = '';
  if (lifted){
    liftedHtml = `<div class="lifted">
      <div class="lifted-lab">${top}<span> · ${totals[top]} observations, ` +
      `${(totals[top]/SU.total*100).toFixed(0)}% of all sulfatases — shown separately ` +
      `so the remaining subfamilies keep a usable colour range</span></div>
      <div class="lifted-row">` +
      SU.genomes.map(g => {
        const n = SU.per_genome[g].tokens[top] || 0;
        return `<span class="lifted-cell" title="${g} · ${top} · ${n}">
          <i style="background:rgba(197,27,125,${Math.min(1,.22+.76*(n/topMax))})"></i>
          ${g} <b>${n}</b></span>`;
      }).join('') + '</div></div>';
  }

  document.getElementById('sulheat').innerHTML = liftedHtml +
    `<table class="heat"><thead>${head}</thead><tbody>${body}</tbody></table>`;

  // Family-level clustering, stated rather than left to be inferred from two
  // pale columns at the edge of the grid.
  document.getElementById('sulfam').innerHTML = SU.family_summary.map(f =>
    `<span class="famchip"><b>${f.family}</b> ${f.total} observation(s), ` +
    `${f.clustered === 0
        ? '<b class="mut">none in any cluster</b>'
        : `<b>${f.clustered}</b> clustered (${f.pct}%)`}</span>`).join('');
}

function renderSulTable(){
  const rows = SU.observations.filter(o => o.clustered).map((o, i) => {
    const c = G.clusters.find(x => x.genome_id === o.genome_id && x.cgc_id === o.cgc_id);
    const members = G.genes.filter(x => x.genome_id === o.genome_id && x.cgc_id === o.cgc_id);
    const fams = [...new Set(members.flatMap(m =>
      (m.cazyme_family || '').split(';').filter(Boolean)))].sort();
    const comp = [
      c.n_cazyme ? c.n_cazyme + ' CAZyme' : '', c.n_sulfatase + ' sulfatase',
      c.n_transporter ? c.n_transporter + ' TC' : '',
      c.n_tf ? c.n_tf + ' TF' : '', c.n_stp ? c.n_stp + ' STP' : '',
    ].filter(Boolean).join(' · ');
    return `<tr data-i="${i}" data-key="${o.genome_id}|${o.cgc_id}" data-gene="${o.gene_id}"
      class="${sulSelected === o.gene_id ? 'selected' : ''}">
      <td>${o.genome_id}</td><td><code>${o.gene_id}</code></td>
      <td><b style="color:${SU.colours.clustered}">${o.token}</b></td>
      <td><b>${o.cgc_id}</b></td><td class="num">${c.span_bp.toLocaleString()}</td>
      <td class="num">${c.n_genes}</td>
      <td class="mut" style="font-size:.7rem">${comp}</td>
      <td class="mut" style="font-size:.7rem">${fams.join(', ') || '—'}</td></tr>`;
  }).join('');
  document.getElementById('sultbody').innerHTML = rows;

  document.querySelectorAll('#sultbody tr').forEach(tr => tr.onclick = () => {
    // Reuses the Increment 1 locus renderer; no second renderer exists.
    selected = tr.dataset.key;
    sulSelected = tr.dataset.gene;
    renderTable(); renderLocus(); renderSulTable(); renderSulContext();
    document.getElementById('neighbourhood').scrollIntoView({behavior:'smooth'});
  });
}

function renderSulContext(){
  const host = document.getElementById('sulcontext');
  if (!sulSelected){ host.innerHTML = ''; host.style.display = 'none'; return; }
  const o = SU.observations.find(x => x.gene_id === sulSelected);
  const c = G.clusters.find(x => x.genome_id === o.genome_id && x.cgc_id === o.cgc_id);
  const g = G.genes.find(x => x.gene_id === o.gene_id);
  host.style.display = '';
  host.innerHTML = `
    <div class="sulctx">
      <div class="sulctx-head">Selected sulfatase</div>
      <div class="locus-meta">
        <div><span>Genome</span>${o.genome_id}</div>
        <div><span>Gene</span>${o.gene_id}</div>
        <div><span>Subfamily</span><b style="color:${SU.colours.clustered}">${o.token}</b></div>
        <div><span>Family</span>${o.family}</div>
        <div><span>Cluster</span>${o.cgc_id}</div>
        <div><span>Contig</span>${c.contig_id}</div>
        <div><span>Coordinates</span>${g ? g.start.toLocaleString()+'–'+g.stop.toLocaleString() : '—'}</div>
        <div><span>Cluster span</span>${c.span_bp.toLocaleString()} bp</div>
      </div>
      <div class="sulctx-comp">Cluster contains:
        ${['n_cazyme:CAZymes','n_sulfatase:sulfatases','n_transporter:transporters',
           'n_tf:TFs','n_stp:STP','n_peptidase:peptidases','n_untyped:no annotation']
          .map(s => { const [k,l] = s.split(':');
            return `<span class="${c[k] ? '' : 'mut'}">${c[k]} ${l}</span>`; }).join(' · ')}
      </div>
      <div class="src-chip">Source: ${o.database || 'SulfAtlas'} via ${o.source_tool || 'diamond'}
        · E-value ${o.evalue} · coverage ${o.coverage}</div>
    </div>`;
}

function renderSulfatase(){
  renderSulDistribution(); renderSulEnrichment();
  renderSulHeatmap(); renderSulTable(); renderSulContext();
}

document.querySelectorAll('th[data-k]').forEach(th =>
  th.onclick = () => {
    const k = th.dataset.k;
    sortAsc = (k === sortKey) ? !sortAsc : true; sortKey = k; renderTable();
  });
document.getElementById('q').oninput = renderTable;
document.getElementById('gf').onchange = renderTable;
function setZoom(next){
  const steps = G.scale.zoom_steps;
  pxPerKb = Math.min(Math.max(next, steps[0]), steps[steps.length-1]);
  document.getElementById('zlabel').textContent = pxPerKb + ' px / kb';
  renderLocus();
}
document.getElementById('zin').onclick = () => {
  const s = G.scale.zoom_steps; setZoom(s.find(v => v > pxPerKb) || s[s.length-1]);
};
document.getElementById('zout').onclick = () => {
  const s = G.scale.zoom_steps;
  setZoom([...s].reverse().find(v => v < pxPerKb) || s[0]);
};
document.getElementById('zreset').onclick = () => setZoom(G.scale.px_per_kb);

document.getElementById('reset').onclick = () => {
  document.getElementById('q').value = ''; document.getElementById('gf').value = '';
  selected = null; renderTable(); renderLocus();
};

renderTable(); renderLocus(); renderCazyme(); renderSulfatase();
"""


def render(clusters, genes, cazyme, sulfatase, provenance, sources, notes) -> str:
    """Assemble the self-contained HTML document."""
    genomes = sorted({c["genome_id"] for c in clusters})
    run = provenance.get("run", {})
    databases = provenance.get("databases", {})

    con = cazyme["tiers"]["consensus"]["total"]
    res = cazyme["tiers"]["resolved"]["total"]

    # The tier effect is reported PER CLASS, not as one overall ratio.
    #
    # An earlier version quoted a single total-CAZyme ratio (1.7x-2.3x here) and
    # attributed the extremes to the richest and poorest genomes. Both were
    # wrong. Averaging across six classes dilutes the effect: it is concentrated
    # in glycoside hydrolases, where it runs 2.0x-7.3x on this dataset, and GH
    # is the class that matters for polysaccharide degradation. And the ranking
    # gloss did not hold — sample4 showed the largest total ratio but was not
    # the CAZyme-poorest genome.
    #
    # So the numbers are computed and the ranking claim is made only where the
    # data supports it, per class, rather than asserted.
    class_effect = []
    for cls in CAZY_CLASSES:
        # TOTALS are over every genome. An earlier version summed only genomes
        # with a non-zero consensus count — the filter needed for the RATIO,
        # since a zero denominator has no ratio — and applying it to the totals
        # dropped resolved-only observations from the class sums. CE reported
        # 18 against a true 23, PL reported 2 against 3.
        con_total = sum(cazyme["tiers"]["consensus"]["classes"][g][cls]
                        for g in cazyme["genomes"])
        res_total = sum(cazyme["tiers"]["resolved"]["classes"][g][cls]
                        for g in cazyme["genomes"])

        # RATIOS are per genome and defined only where the consensus count is
        # non-zero. Genomes excluded from the ratio are counted so the reader
        # knows the range does not cover every genome.
        pairs = []
        no_consensus = 0
        for g in cazyme["genomes"]:
            c = cazyme["tiers"]["consensus"]["classes"][g][cls]
            r = cazyme["tiers"]["resolved"]["classes"][g][cls]
            if c:
                pairs.append((g, c, r, r / c))
            elif r:
                no_consensus += 1
        if not pairs:
            class_effect.append({
                "cls": cls, "consensus": con_total, "resolved": res_total,
                "min_ratio": None, "max_ratio": None, "max_genome": "",
                "max_is_poorest": False, "no_consensus": no_consensus,
            })
            continue
        lo = min(pairs, key=lambda x: x[3])
        hi = max(pairs, key=lambda x: x[3])
        totals = {g: cazyme["tiers"]["resolved"]["classes"][g][cls]
                  for g in cazyme["genomes"]}
        poorest = min(totals, key=totals.get)
        class_effect.append({
            "cls": cls,
            "consensus": con_total,
            "resolved": res_total,
            "no_consensus": no_consensus,
            "min_ratio": lo[3], "min_genome": lo[0],
            "max_ratio": hi[3], "max_genome": hi[0],
            # Stated only when true: does the largest inflation fall on the
            # genome with the least of this class?
            "max_is_poorest": hi[0] == poorest,
        })

    gh = next((c for c in class_effect if c["cls"] == "GH"), None)
    ratios = [res[g] / con[g] for g in cazyme["genomes"] if con[g]]
    n_consensus = sum(con.values())
    n_resolved = sum(res.values())
    n_genomes = len(cazyme["genomes"])
    n_clusters = len(clusters)
    n_cgc_genes = len(genes)
    n_sulf = sum(c["n_sulfatase"] for c in clusters)
    n_single = n_resolved - n_consensus
    n_excluded = sum(cazyme["unclassified"].values())
    n_observations = n_resolved + n_excluded
    n_families = len(cazyme["family_order"]["resolved"])
    n_classes = len(cazyme["classes_present"])
    n_pl = cazyme["class_totals"].get("PL", 0)
    n_total = n_resolved + sum(cazyme["unclassified"].values())
    min_ratio = f"{min(ratios):.1f}" if ratios else "n/a"
    max_ratio = f"{max(ratios):.1f}" if ratios else "n/a"

    def effect_row(e):
        if e["min_ratio"] is None:
            span = ('<td class="num">—</td><td class="num">—</td>'
                    '<td style="color:var(--muted)">no genome has a consensus '
                    'observation in this class</td>')
        else:
            note = ""
            if e["max_is_poorest"] and e["max_ratio"] >= 1.5 * e["min_ratio"]:
                note = (f' — the largest inflation falls on <b>{e["max_genome"]}</b>, '
                        f'which has the least {e["cls"]}')
            excluded = (f' · {e["no_consensus"]} genome(s) excluded from the ratio '
                        f'(no consensus observation)' if e["no_consensus"] else "")
            span = (f'<td class="num">{e["min_ratio"]:.1f}×</td>'
                    f'<td class="num">{e["max_ratio"]:.1f}×</td>'
                    f'<td style="color:var(--muted)">{e["max_genome"]}{note}{excluded}</td>')
        return (f'<tr><td><b>{e["cls"]}</b></td>'
                f'<td class="num">{e["consensus"]}</td>'
                f'<td class="num">{e["resolved"]}</td>{span}</tr>')

    effect_table = "".join(effect_row(e) for e in class_effect)

    gh_sentence = (
        f'The effect is concentrated in <b>glycoside hydrolases</b>: GH counts rise '
        f'from {gh["consensus"]} to {gh["resolved"]} across these genomes, and the '
        f'per-genome inflation runs {gh["min_ratio"]:.1f}× to {gh["max_ratio"]:.1f}×. '
        if gh else "")

    # Row counts come from the parsed data render() holds, not from names in
    # main(): the chip previously referenced cazyme_rows and genes_raw, which
    # are out of scope here, so every run raised NameError before writing.
    su_total = sulfatase["total"]
    su_clustered = sulfatase["clustered"]
    su_pct = sulfatase["clustered_pct"]
    su_genomes = sulfatase["genomes_with_sulfatase"]
    su_substrate = sources.get("substrate_coverage", "coverage not determined")

    row_counts = (f'{sum(1 for _ in cazyme["genomes"])} genomes · '
                  f'{n_observations} CAZyme rows · {len(genes)} CGC gene rows')

    class_legend = "".join(
        f'<span><i style="background:{CLASS_COLOURS[c]}"></i>{c}</span>'
        for c in CAZY_CLASSES)

    payload = {
        "clusters": clusters,
        "genes": genes,
        "cazyme": cazyme,
        "sulfatase": {
            **{k: v for k, v in sulfatase.items() if k != "observations"},
            "observations": sulfatase["observations"],
            "colours": {"clustered": SULFATASE_COLOUR, "isolated": ISOLATED_COLOUR},
        },
        "scale": {
            "px_per_kb": PX_PER_KB,
            "body": GENE_BODY_HEIGHT,
            "tip": GENE_TIP_HEIGHT,
            "tip_len": GENE_TIP_LENGTH,
            "margin_l": MARGIN_LEFT,
            "margin_r": MARGIN_RIGHT,
            "zoom_steps": ZOOM_STEPS,
            "colours": ROLE_COLOURS,
            "labels": ROLE_LABELS,
            "cazy_classes": CAZY_CLASSES,
            "class_colours": CLASS_COLOURS,
        },
    }

    def field(label, value):
        return (f'<div><span>{html.escape(label)}</span>'
                f'{html.escape(str(value)) if value else "<i>not recorded</i>"}</div>')

    provenance_html = "".join([
        field("Run", run.get("run_id_short", "")),
        field("ArcheaFlow", run.get("pipeline_version", "")),
        field("Nextflow", run.get("nextflow_version", "")),
        field("Container engine", run.get("container_engine", "")),
        field("Run started", run.get("started_at", "")),
        field("Report generated", datetime.now(timezone.utc).isoformat(timespec="seconds")),
        field("Report generator", f"build_cazyme_report.py {REPORT_VERSION}"),
    ])

    # Database identity: a fingerprint where no release is knowable. Never an
    # invented version string.
    db_rows = "".join(
        f'<div><span>{html.escape(name)}</span>'
        f'{html.escape((entry.get("fingerprint") or entry.get("status", "unknown"))[:16])}'
        f'{" (content fingerprint)" if entry.get("fingerprint") else ""}</div>'
        for name, entry in sorted(databases.items())
    ) or "<div><i>no database provenance recorded</i></div>"

    # A disagreement between the report's derived counts and the canonical
    # matrices is reported, not hidden: two paths to one number is a place for
    # them to diverge, and the reader must be able to see it if they have.
    notes_html = ""
    if notes:
        items = "".join(f"<li><code>{html.escape(n)}</code></li>" for n in notes[:12])
        notes_html = (
            '<h3 style="margin-top:22px;color:#94530a">Cross-check</h3>'
            '<p style="max-width:78ch">The report derives family counts from '
            '<code>cazyme_table</code> so the tier control works from one file. '
            'Those counts were compared against the canonical matrices and '
            f'<b>{len(notes)} disagreement(s)</b> were found:</p>'
            f'<ul style="max-width:78ch">{items}</ul>')

    total_sulfatase = sum(c["n_sulfatase"] for c in clusters)

    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>ArcheaFlow — CAZyme &amp; Carbohydrate Functional Landscape</title>
<style>{CSS}</style></head><body>

<header id="top">
  <h1>ArcheaFlow <em>·</em> CAZyme &amp; Carbohydrate Functional Landscape</h1>
  <div class="sub">{len(clusters)} carbohydrate gene clusters across {len(genomes)} genomes ·
    {len(genes)} clustered genes · {total_sulfatase} carrying a sulfatase annotation ·
    run <code>{html.escape(run.get('run_id_short','unknown'))}</code></div>
</header>

<nav class="report-nav" aria-label="Report sections">
  <a href="#overview">Overview</a><a href="#genomes">Genomes</a><a href="#repertoire">CAZyme</a>
  <a href="#families">Families</a><a href="#sulfatase">Sulfatases</a>
    <a href="#atlas">CGC Atlas</a>
  <a href="#neighbourhood">Neighbourhood</a><a href="#provenance">Provenance</a>
</nav>

<main>
<section id="overview">
  <h2>How to read this report <span class="badge badge-derived">Method</span></h2>
  <div class="method">
    <div><b>CGC annotations</b> are dbCAN observations made in the gene-cluster
      context. <code>gene_type</code> is its single primary call and is never used
      for counting.</div>
    <div><b>Sulfatases</b> are identified from the complete annotation content, so
      a gene typed <code>CAZyme</code> that also carries a sulfatase annotation is
      counted as both.</div>
    <div><b>Canonical CAZyme evidence</b> is a separate path derived from several
      tools. A gene may appear there and not here, or the reverse. This report does
      not reconcile them.</div>
    <div><b>Counts overlap by design.</b> Category columns do not sum to the gene
      total, because one gene can belong to several categories.</div>
  </div>
</section>

<section>
  <h2>Overview <span class="badge badge-derived">Derived metric</span></h2>
  <p class="note">Every figure is computed from canonical tables; hover a tile for
    its source.</p>
  <div class="kpi primary">
    <div title="Source: cgc_gene_table. Calculation: distinct genome_id."><b class="metric">{n_genomes}</b><span>Genomes</span><span class="kpi-help">analysis universe</span></div>
    <div title="Source: cazyme_table. Calculation: all rows, any tier, including unclassified. Evidence: one row is one family assignment for one gene, not one gene."><b class="metric">{n_observations}</b><span>CAZyme observations</span><span class="kpi-help">canonical rows</span></div>
    <div title="Source: cgc_gene_table. Calculation: distinct (genome_id, cgc_id) pairs."><b class="metric">{n_clusters}</b><span>CGCs</span><span class="kpi-help">clustered loci</span></div>
    <div title="Source: cgc_gene_table. Calculation: rows with is_sulfatase=True."><b class="metric">{n_sulf}</b><span>Sulfatases in CGCs</span><span class="kpi-help">annotation-derived</span></div>
  </div>
  <div class="kpi-strip-label">Evidence and repertoire</div>
  <div class="kpi secondary">
    <div title="Source: cazyme_table. Calculation: consensus_call=True, n_tools≥2, unclassified=False. Evidence: two or more of DIAMOND, HMMER and dbCAN-sub agree on the family."><b>{n_consensus}</b><span>Consensus</span></div>
    <div title="Source: cazyme_table. Calculation: consensus + resolved-only. Evidence: every assigned family, including those resting on a single tool."><b>{n_resolved}</b><span>Resolved total</span></div>
    <div title="Source: cazyme_table. Calculation: unclassified_family=True. Evidence: no family could be assigned; in neither tier, and not silently dropped."><b>{n_excluded}</b><span>Excluded</span></div>
    <div title="Source: cazyme_table. Calculation: distinct cazy_subfamily in the resolved tier. Evidence: official CAZy subfamilies retained, dbCAN-sub eCAMI clusters collapsed."><b>{n_families}</b><span>CAZy families</span></div>
  </div>
  <div class="kpi secondary">
    <div title="Fixed class universe: GH, GT, CE, PL, AA, CBM."><b>{n_classes}/6</b><span>Classes present</span></div>
    <div title="Source: cazyme_table. Calculation: resolved-tier rows with cazy_class=PL. Evidence: polysaccharide lyases are reported however rare, never collapsed into an other category."><b>{n_pl}</b><span>PL observations</span></div>
    <div title="Source: cazyme_table. Calculation: resolved minus consensus. Evidence: observations resting on exactly one tool — the difference the tier control exposes."><b>{n_single}</b><span>Resolved-only</span></div>
    <div title="Source: cazyme_table. Calculation: per-genome resolved/consensus totals, computed only where the consensus count is non-zero. Evidence: a genome with no consensus observation has no ratio, and is excluded rather than counted as zero."><b>{min_ratio}–{max_ratio}×</b><span>Expansion range</span></div>
  </div>
</section>

<section id="genomes">
  <h2>Genome summary <span class="badge badge-derived">Derived metric</span></h2>
  <p class="note">Click a genome to filter the CGC Atlas below. The two CAZyme
    columns are the same observations counted under different evidence
    requirements — see the note in the next panel.</p>
  <div class="wrap" style="max-height:none"><table>
    <thead><tr><th class="tbl-genome">Genome</th><th class="tbl-cazyme num">CAZyme (consensus)</th><th class="tbl-cazyme num">CAZyme (resolved)</th>
      <th class="tbl-coordinate num">Ratio</th><th class="tbl-coordinate num">Unclassified</th><th class="tbl-cluster num">CGCs</th><th class="tbl-sulfatase num">Sulfatases in CGCs</th></tr></thead>
    <tbody id="gsum"></tbody></table></div>
</section>

<section id="repertoire">
  <h2>CAZyme repertoire <span class="badge badge-annotation">Annotation</span>
      <span class="badge badge-derived">Derived metric</span></h2>

  <div class="tierbox">
    <b>Evidence tier is not a display preference.</b> <b>Consensus</b> counts only
    observations where two or more of DIAMOND, HMMER and dbCAN-sub agree — dbCAN's
    own call. <b>Resolved</b> adds every family assigned on a single tool's
    evidence. In this dataset {n_single} of {n_total} observations rest on one tool.

    <p style="margin:9px 0 0">{gh_sentence}An overall CAZyme ratio would
    understate this: averaging across six classes dilutes an effect that is not
    evenly distributed, and GH is the class that bears on polysaccharide
    degradation. The per-class figures are below.</p>

    <p style="margin:9px 0 0">Consensus is the default because it is the
    conservative choice; the resolved figure is shown alongside so the difference
    is visible without a click.</p>
  </div>
  <div class="source-strip">
    <span class="source-chip">Source: cazyme_table.tsv</span>
    <span class="source-chip">Tier: canonical fields</span>
    <span class="source-chip muted">{n_genomes} genomes · {n_total} observations</span>
  </div>
  <div class="class-summary" aria-label="Resolved CAZy class totals">
    {"".join(
      f'<div class="class-chip tbl-{c.lower()}"><b>{html.escape(c)}</b>'
      f'<span>{cazyme["class_totals"][c]} observations</span></div>'
      for c in CAZY_CLASSES
    )}
  </div>

  <details style="margin-bottom:13px">
    <summary style="cursor:pointer;font-size:12.5px;color:var(--accent);
      margin-bottom:8px">Tier effect by CAZy class</summary>
    <div class="wrap" style="max-height:none;max-width:880px"><table>
      <thead><tr><th class="tbl-coordinate">Class</th><th class="tbl-cazyme num">Consensus</th><th class="tbl-cazyme num">Resolved</th>
        <th class="tbl-coordinate num">Lowest ratio</th><th class="tbl-coordinate num">Highest ratio</th><th class="tbl-coordinate">Highest in</th></tr></thead>
      <tbody>{effect_table}</tbody></table></div>
    <p class="note" style="margin-top:8px">Ratios are per genome, computed only
      where the consensus count is non-zero. A class absent from a genome
      contributes no ratio rather than a zero.</p>
  </details>

  <div class="controls" style="align-items:flex-start">
    <div>
      <div class="ctl-head">Evidence tier</div>
      <label class="opt"><input type="radio" name="tier" value="consensus" checked> Consensus</label>
      <label class="opt"><input type="radio" name="tier" value="resolved"> Resolved</label>
      <div class="ctl-note">
        <b>Consensus</b>: <code>consensus_call=True</code>, <code>n_tools≥2</code>,
        <code>unclassified=False</code>.<br>
        <b>Resolved</b>: all non-unclassified observations — consensus plus
        resolved-only.<br>
        Changing the evidence tier changes both the number of supported
        observations and, potentially, their class composition.
      </div>
    </div>
    <div style="border-left:1px solid var(--line);padding-left:18px;margin-left:4px">
      <div class="ctl-head">Display</div>
      <label class="opt"><input type="radio" name="display" value="count" checked> Counts</label>
      <label class="opt"><input type="radio" name="display" value="proportion"> Proportion</label>
      <div class="ctl-note">
        <b>Counts</b>: absolute, one fixed scale shared by both tiers.<br>
        <b>Proportion</b>: each genome normalised to 100% — composition, not
        magnitude.
      </div>
    </div>
  </div>
  <p class="note" id="axisnote" style="margin:4px 0 2px"></p>
  <div class="source-strip" style="margin-bottom:.55rem">
    <span class="source-chip" id="tierstate"></span>
  </div>
  <div id="cbars"></div>
  <div class="caxis" id="caxis"></div>
  <div class="legend">{class_legend}</div>
</section>

<section id="families">
  <h2>Family distribution <span class="badge badge-annotation">Annotation</span></h2>
  <p class="note">Cell values are <b>observation counts</b> and reconcile row by
    row with the class bars above: a genome's GH cells sum to its GH bar. The
    summary line below counts <b>distinct families</b>, which is a different
    quantity — 24 GH families can hold 23 GH observations in one genome and 16 in
    another.<br>
    Genome × CAZy family at <code>cazy_subfamily</code> resolution:
    official CAZy subfamilies retained, dbCAN-sub eCAMI clusters collapsed. Follows
    the tier selected above.</p>
  <div class="controls">
    <label class="opt"><input type="radio" name="hmode" value="count" checked> Copy number</label>
    <label class="opt"><input type="radio" name="hmode" value="presence"> Presence</label>
    <span style="border-left:1px solid var(--line);padding-left:14px">
      Present in ≥ <input type="range" id="prev" min="1" max="{n_genomes}" value="1"
        style="vertical-align:middle;width:110px"> <b id="prevlab">1</b> genome(s)</span>
    <span class="note" style="margin:0" id="hcount"></span>
  </div>
  <div class="wrap family-panel" aria-label="Genome by CAZy family heatmap"><div id="heat" style="padding:9px"></div></div>
</section>

<section id="sulfatase">
  <h2>Sulfatase landscape <span class="badge badge-annotation">Annotation</span>
      <span class="badge badge-derived">Derived metric</span></h2>

  <div class="method" style="grid-template-columns:1fr">
    <div><b>One annotation layer, no evidence tier.</b> Sulfatase observations are
      presented as a single layer; no consensus/resolved tier is applied, because
      none exists for them. Appearing in <code>sulfatase_table</code> does not make
      an observation high-confidence — it means a SulfAtlas hit was recorded, and
      the E-value is shown for each one.</div>
    <div><b>Clustered means joined, not adjacent.</b> A sulfatase is clustered when
      its gene is a member of a CAZyme gene cluster in <code>cgc_gene_table</code>.
      Membership is never inferred from coordinates. <b>Isolated is the normal
      state</b> — most sulfatases are not in clusters — and isolated observations
      are counted and shown, never dropped.</div>
  </div>

  <div class="kpi primary">
    <div title="Source: sulfatase_table. Calculation: all rows."><b>{su_total}</b><span>Sulfatase observations</span></div>
    <div title="Source: the sulfatase_table x cgc_gene_table join. Calculation: rows whose gene is a member of a CAZyme gene cluster."><b>{su_clustered}</b><span>In CAZyme clusters</span></div>
    <div title="Calculation: clustered / total observations. The denominator is every sulfatase, not every cluster."><b>{su_pct}%</b><span>of all sulfatases</span></div>
    <div title="Source: sulfatase_table. Calculation: genomes with at least one observation."><b>{su_genomes}</b><span>Genomes with sulfatases</span></div>
  </div>

  <h3 class="subhead">Clustering is uneven across genomes</h3>
  <p class="note">Per genome, sulfatases in clusters against those outside, on one
    shared scale. ● clustered · ○ isolated. Percentages are of each genome's own
    sulfatase total.</p>
  <div id="suldist"></div>

  <h3 class="subhead">Clustered sulfatases are not a random draw</h3>
  <p class="note">If cluster membership were incidental, subfamilies inside clusters
    would mirror those outside. Enrichment compares a subfamily's share of the
    clustered set with its share of the isolated set. <b>Both raw counts are shown
    beside every ratio</b>: at this sample size a ratio can rest on a handful of
    observations, and a multiplier quoted without its counts would claim more than
    the data supports.</p>
  <div class="wrap" style="max-height:340px"><table>
    <thead><tr><th class="h-tok">Subfamily</th><th class="num h-sul">In clusters</th>
      <th class="num">Isolated</th><th class="num">Enrichment</th>
      <th>Counts behind the ratio</th>
      <th class="h-ctx">CAZy families in the same clusters</th></tr></thead>
    <tbody id="sulenrich"></tbody></table></div>

  <h3 class="subhead">Subfamily repertoire per genome</h3>
  <p class="note">Genome × SulfAtlas subfamily, ordered by abundance. <code>S3</code> and
    <code>S4</code> appear at family level, where no subfamily was assigned.
    The final column counts <b>distinct subfamilies</b> — a count of labels,
    not a diversity index.</p>
  <!-- The matrix keeps a neutral surface. The amber tint marks the section;
       inside the matrix, colour carries data, and a tinted ground would shift
       every cell's apparent value. -->
  <div class="wrap heat-surface"><div id="sulheat"></div></div>
  <div id="sulfam" style="margin-top:.6rem"></div>

  <h3 class="subhead">The clustered sulfatases and their loci</h3>
  <p class="note">Click a row to open its cluster in the genomic neighbourhood
    below, with the sulfatase gene highlighted.</p>
  <div class="wrap" style="max-height:none"><table>
    <thead><tr><th class="h-gen">Genome</th><th class="h-gen">Gene</th>
      <th class="h-tok">Subfamily</th><th class="h-gen">Cluster</th>
      <th class="num">Span</th><th class="num">Genes</th>
      <th class="h-ctx">Composition</th><th class="h-ctx">CAZy families present</th>
    </tr></thead><tbody id="sultbody"></tbody></table></div>

  <div class="tierbox" style="margin-top:.9rem">
    <b>Scale caveat.</b> These figures come from {su_genomes} genomes. Enrichment
    ratios resting on single-digit counts are provisional and should be read as
    hypotheses for a larger dataset, not as results. The counts beside each ratio
    are there so a reader can judge that for themselves.
  </div>

  <div class="method" style="grid-template-columns:1fr;margin-top:.7rem">
    <div><b>Substrate interpretation is deferred.</b> Substrate-level analysis is
      not presented here because substrate coverage is incomplete in the current
      canonical annotation layer: {su_substrate}. An absent substrate assignment
      means <b>unknown</b>, not evidence that no substrate is acted upon, and the
      two are never conflated. Per-gene substrate values remain in
      <code>cazyme_table</code>.</div>
  </div>
</section>

<section id="atlas">
  <h2>CGC Atlas <span class="badge badge-context">Genomic context</span>
      <span class="badge badge-derived">Derived metric</span></h2>
  <p class="note">One row per cluster, derived from <code>cgc_gene_table</code>.
    Counts use the annotation-derived flags rather than dbCAN's single
    <code>gene_type</code> call, so a gene that is both a CAZyme and a sulfatase
    is counted in both columns — <b>categories overlap and the counts do not sum
    to the gene total.</b> "No annotation" counts cluster members for which the
    canonical CGC table records zero dbCAN annotations — which is a weaker and
    more defensible claim than "dbCAN evaluated this gene and assigned no
    category". They are members of the locus either way.</p>

  <div class="controls">
    <input type="search" id="q" placeholder="Search genome, cluster, contig, family…" size="34">
    <select id="gf"><option value="">All genomes</option>
      {"".join(f'<option>{html.escape(g)}</option>' for g in genomes)}</select>
    <button id="reset">Reset</button>
    <span class="note" style="margin:0" id="count"></span>
  </div>

  <div class="wrap"><table aria-label="CGC Atlas">
    <thead><tr>
      <th class="tbl-genome" data-k="genome_id">Genome</th>
      <th class="tbl-cluster" data-k="cgc_id">Cluster</th>
      <th class="tbl-cluster" data-k="contig_id">Contig</th>
      <th class="tbl-coordinate num" data-k="start">Start</th>
      <th class="tbl-coordinate num" data-k="end">End</th>
      <th class="tbl-coordinate num" data-k="span_bp">Span</th>
      <th class="tbl-coordinate num" data-k="n_genes">Genes</th>
      <th class="tbl-cazyme num" data-k="n_cazyme">CAZyme</th>
      <th class="tbl-transporter num" data-k="n_transporter">TC</th>
      <th class="tbl-tf num" data-k="n_tf">TF</th>
      <th class="tbl-stp num" data-k="n_stp">STP</th>
      <th class="tbl-sulfatase num" data-k="n_sulfatase">Sulfatase</th>
      <th class="tbl-peptidase num" data-k="n_peptidase">Peptidase</th>
      <th class="tbl-noann num" data-k="n_untyped">No annotation</th></tr></thead><tbody id="tbody"></tbody>
  </table></div>
</section>

<section id="neighbourhood">
  <h2>Genomic neighbourhood <span class="badge badge-annotation">Annotation</span>
      <span class="badge badge-context">Genomic context</span></h2>
  <p class="note" style="max-width:none">Drawn at a constant {PX_PER_KB} pixels per kilobase, so a cluster's
    width reflects its actual span and genes keep their real relative sizes and
    distances. Arrows point in the direction of transcription. A gene carrying more than
    one annotation has a coloured dot above it for each ADDITIONAL role, so a
    three-role gene shows two dots rather than losing one silently. Genes narrower
    than 6 px are drawn at that minimum and counted in the legend.</p>
  <div class="controls" style="margin-bottom:10px">
    <label style="font-size:12.5px;color:var(--muted)">Scale</label>
    <button id="zout">−</button>
    <span id="zlabel" style="font-size:12.5px;min-width:74px;text-align:center">{PX_PER_KB:.0f} px / kb</span>
    <button id="zin">+</button>
    <button id="zreset">Default</button>
    <span class="note" style="margin:0">The default is the declared scientific scale.
      Zoom changes the drawn scale and says so.</span>
  </div>
  <div id="sulcontext"></div>
  <div class="hero-locus">
    <div class="panel-note">Selected CGC context · click any CGC row above to change the locus.</div>
    <div class="locus" id="locus"></div>
  </div>
</section>
</main>

<footer id="provenance">
  <h3>Provenance</h3>
  <div class="source-strip" style="margin-top:0">
    <span class="source-chip">Generator {html.escape(REPORT_VERSION)}</span>
    <span class="source-chip">Canonical inputs only</span>
    <span class="source-chip muted">{row_counts}</span>
  </div>
  <div class="prov">{provenance_html}</div>
  <h3 style="margin-top:22px">Reference databases</h3>
  <div class="prov">{db_rows}</div>
  <h3 style="margin-top:22px">Sources</h3>
  <div class="prov">{"".join(field(k, v) for k, v in sources.items())}</div>
  {notes_html}
  <p style="margin-top:20px;max-width:78ch">Cluster membership and gene typing are
    dbCAN observations in the CGC context. They are a separate evidence path from the
    canonical CAZyme annotation table, which is derived from several tools; a gene may
    appear in one and not the other, and this report does not reconcile them.</p>
</footer>

<script>const REPORT_DATA = {json.dumps(payload, separators=(',', ':'))};</script>
<script>{JS}</script>
</body></html>"""


def main():
    parser = argparse.ArgumentParser(
        description="Build the ArcheaFlow CAZyme & carbohydrate HTML report."
    )
    parser.add_argument("--canonical-dir", required=True)
    parser.add_argument("--output", "-o", required=True)
    args = parser.parse_args()

    canonical = Path(args.canonical_dir)
    gene_path = canonical / "cgc_gene_table.tsv"

    if not gene_path.is_file():
        raise SystemExit(
            f"ERROR: {gene_path} not found.\n"
            f"  The CGC Atlas is derived from cgc_gene_table, which is produced by\n"
            f"  CANONICAL_TABLES when dbCAN output is present. Without it there are\n"
            f"  no clusters to report."
        )

    genes_raw = read_tsv(gene_path)
    required = {"genome_id", "cgc_id", "gene_id", "contig_id", "gene_start",
                "gene_stop", "gene_strand", "gene_type", "n_annotations",
                "is_cazyme", "is_sulfatase", "annotation_raw"}
    missing = required.difference(genes_raw[0].keys() if genes_raw else set())
    if missing:
        raise SystemExit(
            f"ERROR: {gene_path} is missing required column(s): {sorted(missing)}.\n"
            f"  Expected canonical schema 0.8.0 or later."
        )

    clusters = summarise_clusters(genes_raw)
    genes = prepare_genes(genes_raw)
    provenance = read_provenance(canonical / "provenance.yml")

    cazyme_path = canonical / "cazyme_table.tsv"
    if not cazyme_path.is_file():
        raise SystemExit(
            f"ERROR: {cazyme_path} not found.\n"
            f"  The CAZyme repertoire and family distribution are derived from it."
        )
    cazyme_rows = read_tsv(cazyme_path)
    cazyme = aggregate_cazymes(cazyme_rows)

    sulfatase_path = canonical / "sulfatase_table.tsv"
    if not sulfatase_path.is_file():
        raise SystemExit(
            f"ERROR: {sulfatase_path} not found.\n"
            f"  The sulfatase landscape is derived from it and from the join to\n"
            f"  cgc_gene_table. Both must come from the SAME canonical directory:\n"
            f"  joining tables across runs would relate observations that were\n"
            f"  never computed together."
        )
    sulfatase_rows = read_tsv(sulfatase_path)
    sulfatase = aggregate_sulfatases(sulfatase_rows, genes_raw)

    orphans = check_sulfatase_join(sulfatase, genes_raw)
    if orphans:
        detail = "\n".join(f"    {o}" for o in orphans[:15])
        raise SystemExit(
            f"ERROR: {len(orphans)} gene(s) typed as a sulfatase in the CGC layer "
            f"are absent from sulfatase_table.\n{detail}\n"
            f"  The report is not written. This is a disagreement between two\n"
            f"  evidence paths — dbCAN's CGC annotation and the SulfAtlas search —\n"
            f"  and it is not resolved by preferring one of them."
        )
    print(f"# sulfatase join: {sulfatase['clustered']} clustered, "
          f"{sulfatase['isolated']} isolated, 0 orphan "
          f"({sulfatase['clustered_pct']}% of {sulfatase['total']} observations)",
          file=sys.stderr)
    internal = check_internal_consistency(cazyme, cazyme_rows)
    if internal:
        detail = "\n".join(f"    {n}" for n in internal[:15])
        more = f"\n    ... and {len(internal) - 15} more" if len(internal) > 15 else ""
        raise SystemExit(
            f"ERROR: {len(internal)} internal inconsistency(ies) — the CAZyme "
            f"class bars and the family heatmap do not describe the same "
            f"observations.\n{detail}{more}\n"
            f"  The report is not written. Every classified row must carry both\n"
            f"  a cazy_class and a family; a row with one and not the other\n"
            f"  enters one panel and not the other."
        )
    print("# internal check: class totals reconcile with family totals in both tiers",
          file=sys.stderr)

    notes, skipped = check_against_matrices(cazyme, canonical)

    for note in skipped:
        print(f"# NOTE: {note}", file=sys.stderr)

    # A disagreement is a HARD ERROR. The report derives family counts from
    # cazyme_table so the tier control works from one file; the canonical
    # matrices are the independent check on that derivation. If the two differ,
    # one of them is wrong and rendering either would publish a number nobody
    # has verified. The matrix is not silently adopted as the truth, and no
    # genome or family is dropped to make the comparison succeed.
    if notes:
        detail = "\n".join(f"    {n}" for n in notes[:20])
        more = f"\n    ... and {len(notes) - 20} more" if len(notes) > 20 else ""
        raise SystemExit(
            f"ERROR: {len(notes)} disagreement(s) between counts derived from "
            f"cazyme_table and the canonical matrices.\n{detail}{more}\n"
            f"  The report is not written. Resolve the discrepancy — either the\n"
            f"  matrices are stale relative to cazyme_table, or the tier\n"
            f"  derivation in this generator is wrong."
        )
    if not skipped:
        print("# cross-check: derived counts agree with both canonical matrices "
              "on genome universe, family universe and every value", file=sys.stderr)

    substrate_known = sum(1 for r in cazyme_rows if (r.get("substrate") or "").strip())
    sources = {"substrate_coverage":
                 f"{substrate_known} of {len(cazyme_rows)} CAZyme observations "
                 f"({100*substrate_known/len(cazyme_rows):.1f}%) carry a predicted "
                 f"substrate",
               "cgc_gene_table.tsv": f"{len(genes_raw)} rows",
               "cazyme_table.tsv": f"{len(cazyme_rows)} rows",
               "provenance.yml": "present" if provenance else "absent"}

    Path(args.output).write_text(
        render(clusters, genes, cazyme, sulfatase, provenance, sources, notes))

    con = sum(cazyme["tiers"]["consensus"]["total"].values())
    res = sum(cazyme["tiers"]["resolved"]["total"].values())
    print(f"# {len(clusters)} clusters, {len(genes)} clustered genes, "
          f"{sum(c['n_sulfatase'] for c in clusters)} sulfatase annotations",
          file=sys.stderr)
    print(f"# CAZymes: {con} consensus / {res} resolved "
          f"({res - con} single-tool), "
          f"{sum(cazyme['unclassified'].values())} unclassified", file=sys.stderr)
    print(f"# written: {args.output}", file=sys.stderr)


if __name__ == "__main__":
    main()