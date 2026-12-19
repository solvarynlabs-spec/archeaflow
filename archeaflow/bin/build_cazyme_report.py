#!/usr/bin/env python3
"""
build_cazyme_report.py — ArcheaFlow CAZyme & Carbohydrate Functional Landscape.

Increment 1–2: report shell, provenance, evidence badges, CGC Atlas, genomic
locus view, CAZyme repertoire, evidence-tier comparison and family distribution.

Frontend polish in 0.3.3: unified ocean‑blue theme, dark/light mode, no orange,
full‑width layout, consistent whitespace. Analytical semantics unchanged.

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
import os
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

# Single source of truth for the generator version. Rendered in the footer and
# in the header source strip; never written literally anywhere else, so the two
# cannot drift apart.
REPORT_VERSION = "0.5.0"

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


def load_proteome(canonical: Path) -> Optional[dict]:
    """
    Genome-level proteome properties and the pI distribution.

    Optional: a canonical directory built before schema 0.7.0 has neither
    file, and the report renders without the panel rather than failing. The
    proteome layer is the only canonical layer that is genome-resolved rather
    than gene-resolved, so it joins the rest of the chain at genome level and
    no further down. A question about one CAZyme's pI cannot be answered from
    these tables; a question about a genome's proteome background can.
    """
    summary_path = canonical / "proteome_table.tsv"
    if not summary_path.is_file():
        return None

    rows = read_tsv(summary_path)
    summary = {}
    for row in rows:
        def num(key):
            value = (row.get(key) or "").strip()
            return float(value) if value else None
        summary[row["genome_id"]] = {
            "n_proteins": int(row["n_proteins"]) if row.get("n_proteins") else None,
            "median_pI": num("median_pI"),
            "mean_pI": num("mean_pI"),
            "pi_below_5_fraction": num("pi_below_5_fraction"),
            "acidic_fraction": num("acidic_fraction"),
            "basic_fraction": num("basic_fraction"),
            "lysine_fraction": num("lysine_fraction"),
            "r_k_ratio": num("r_k_ratio"),
            "asn_gln_fraction": num("asn_gln_fraction"),
            "pi_method": row.get("pi_method", ""),
        }

    profile = defaultdict(list)
    profile_path = canonical / "proteome_pi_profile.tsv"
    if profile_path.is_file():
        for row in read_tsv(profile_path):
            profile[row["genome_id"]].append(
                (float(row["pi_bin"]), int(row["protein_count"])))
        for genome in profile:
            profile[genome].sort()

    return {
        "summary": summary,
        "profile": {g: v for g, v in profile.items()},
        "genomes": sorted(summary),
        "pi_method": next((v["pi_method"] for v in summary.values() if v["pi_method"]), ""),
    }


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


# =============================================================================
# REPORT CATALOG
# =============================================================================
#
# Every file a canonical directory can contain, mapped to where (and whether) it
# appears in this report. The report then verifies that a canonical run does not
# produce a table nobody looks at: a produced file with no entry here, or with an
# inspection-only entry that is never depicted, is a discrepancy and the report
# is not written.
#
# `section` is the report section the file feeds; `appendix` marks raw matrices
# that are listed in the data-catalog appendix rather than drawn as a headline
# panel. `ranking` gives an ordered sense of the row explanation; the exact
# numbers are recomputed in loaders below.
CATALOG_DEFS = [
    # Annotation layer (headline tables)
    {"file": "cazyme_table.tsv", "category": "Annotation", "producer": "build_cazyme_table.py",
     "source": "dbCAN (HMMER, DIAMOND, dbCAN-sub)", "section": "CAZyme repertoire",
     "appendix": False, "note": "Core observation table; every CAZyme panel derives from it."},
    {"file": "sulfatase_table.tsv", "category": "Annotation", "producer": "build_sulfatase_table.py",
     "source": "SulfAtlas (DIAMOND)", "section": "Sulfatase landscape",
     "appendix": False, "note": "Core observation table; clustering joins against cgc_gene_table."},
    {"file": "cgc_gene_table.tsv", "category": "Annotation", "producer": "build_cgc_gene_table.py",
     "source": "dbCAN-CGC annotation", "section": "CGC Atlas",
     "appendix": False, "note": "Gene-level CGC membership; drives clusters, neighbourhood, sulfatase join."},

    # Derived matrices (presented at family/subfamily level, full matrices in appendix)
    {"file": "cazyme_matrix.tsv", "category": "Derived", "producer": "build_cazyme_matrix.py",
     "source": "derived from cazyme_table", "section": "Family distribution (consensus tier)",
     "appendix": True, "note": "Consensus-tier matrix; cross-checked against derived counts."},
    {"file": "cazyme_matrix_resolved.tsv", "category": "Derived", "producer": "build_cazyme_matrix.py",
     "source": "derived from cazyme_table", "section": "Family distribution (resolved tier)",
     "appendix": True, "note": "Resolved-tier matrix; cross-checked against derived counts."},
    {"file": "cazyme_presence_absence.tsv", "category": "Derived", "producer": "build_cazyme_matrix.py",
     "source": "derived from cazyme_table", "section": "Data catalog appendix",
     "appendix": True, "note": "Consensus presence/absence at cazy_subfamily resolution."},
    {"file": "cazyme_presence_absence_resolved.tsv", "category": "Derived", "producer": "build_cazyme_matrix.py",
     "source": "derived from cazyme_table", "section": "Data catalog appendix",
     "appendix": True, "note": "Resolved presence/absence at cazy_subfamily resolution."},
    {"file": "sulfatase_matrix.tsv", "category": "Derived", "producer": "build_sulfatase_matrix.py",
     "source": "derived from sulfatase_table", "section": "Data catalog appendix",
     "appendix": True, "note": "Genome × sulfatase token counts."},
    {"file": "sulfatase_presence_absence.tsv", "category": "Derived", "producer": "build_sulfatase_matrix.py",
     "source": "derived from sulfatase_table", "section": "Data catalog appendix",
     "appendix": True, "note": "Sulfatase presence/absence."},
    {"file": "sulfatase_family_matrix.tsv", "category": "Derived", "producer": "build_sulfatase_matrix.py",
     "source": "derived from sulfatase_table", "section": "Data catalog appendix",
     "appendix": True, "note": "Genome × sulfatase family counts (S3/S4 at family level)."},
    {"file": "sulfatase_family_presence_absence.tsv", "category": "Derived", "producer": "build_sulfatase_matrix.py",
     "source": "derived from sulfatase_table", "section": "Data catalog appendix",
     "appendix": True, "note": "Sulfatase family presence/absence."},
    {"file": "cgc_annotation_matrix.tsv", "category": "Derived", "producer": "build_cgc_annotation_matrix.py",
     "source": "derived from cgc_gene_table", "section": "CGC annotation matrix",
     "appendix": True, "note": "Genome × annotation token counts in the CGC layer."},
    {"file": "cgc_summary_matrix.tsv", "category": "Derived", "producer": "build_cgc_summary_matrix.py",
     "source": "derived from cgc_gene_table", "section": "CGC summary matrix",
     "appendix": True, "note": "Per-genome CGC aggregate statistics."},

    # Newly integrated result classes
    {"file": "substrate_matrix.tsv", "category": "Annotation", "producer": "build_substrate_matrix.py",
     "source": "dbCAN-sub HMM search", "section": "Substrate associations",
     "appendix": False, "note": "Genome × substrate counts from dbCAN-sub annotations."},
    {"file": "amp_table.tsv", "category": "Annotation", "producer": "build_funcscan_tables.py",
     "source": "FUNCScan AMP (Macrel, Neubi, AMPir, AMPlyfy, dRAMP)", "section": "FUNCScan — AMP",
     "appendix": False, "note": "Antimicrobial-peptide observations."},
    {"file": "arg_table.tsv", "category": "Annotation", "producer": "build_funcscan_tables.py",
     "source": "FUNCScan ARG (CARD, DeepARG, fARGene, NCBI)", "section": "FUNCScan — ARG",
     "appendix": False, "note": "Antimicrobial-resistance-gene observations."},
    {"file": "bgc_table.tsv", "category": "Annotation", "producer": "build_funcscan_tables.py",
     "source": "FUNCScan BGC (antiSMASH)", "section": "FUNCScan — BGC",
     "appendix": False, "note": "Biosynthetic gene cluster observations."},

    # Read-level taxonomic profiling (Stage 2I). The tables carry per-sample
    # transcribed native counts; the report lists them in the data-catalog
    # appendix rather than drawing headline panels — Kraken2/Bracken coverage
    # is presented per genome elsewhere, and a raw taxon listing is inspection
    # data, not a headline observation.
    {"file": "taxonomic_profile_table.tsv", "category": "Taxonomic profiling",
     "producer": "build_taxprofiler_table.py",
     "source": "nf-core/taxprofiler (Kraken2/Bracken + Taxpasta)",
     "section": "Data catalog appendix",
     "appendix": True, "note": "Transcribed native read counts per genome, tool, database and taxon."},
    {"file": "taxonomic_profile_status.tsv", "category": "Taxonomic profiling",
     "producer": "build_taxprofiler_table.py",
     "source": "nf-core/taxprofiler (Kraken2/Bracken + Taxpasta)",
     "section": "Data catalog appendix",
     "appendix": True, "note": "Per-profile stage outcome (SUCCESS / NO_HITS / SKIPPED) per genome, tool and database."},

    # Genome / QC layer
    {"file": "genome_table.tsv", "category": "Genome", "producer": "build_genome_table.py",
     "source": "QUAST, CheckM2", "section": "Dataset & QC",
     "appendix": False, "note": "Assembly statistics and CheckM2 completeness per genome."},
    {"file": "qc_table.tsv", "category": "Genome", "producer": "build_qc_table.py",
     "source": "CheckM2, BUSCO, Kraken2, barrnap, tRNAscan-SE", "section": "Dataset & QC",
     "appendix": False, "note": "QC gates (MIMAG, BUSCO, taxonomy, rRNA, tRNA) per genome."},
    {"file": "mag_table.tsv", "category": "Genome", "producer": "build_mag_table.py",
     "source": "MAG summaries (binqc/mag_qc)", "section": "Dataset & QC",
     "appendix": False, "note": "MAG provenance and status per genome."},
    {"file": "ssu_heterogeneity_table.tsv", "category": "Genome", "producer": "build_ssu_heterogeneity_table.py",
     "source": "barrnap 16S, MAFFT", "section": "Dataset & QC",
     "appendix": False, "note": "16S copy number and sequence heterogeneity."},
    {"file": "genome_ids.tsv", "category": "Genome", "producer": "canonical id manifest",
     "source": "CANONICAL_TABLES", "section": "Dataset & QC appendix",
     "appendix": True, "note": "genome_id → staged filename identity mapping."},

    # Comparative genomics
    {"file": "mash_table.tsv", "category": "Comparative", "producer": "build_comparative_tables.py",
     "source": "Mash", "section": "Comparative genomics",
     "appendix": False, "note": "All-pairs Mash sketches and p-values."},
    {"file": "fastani_table.tsv", "category": "Comparative", "producer": "build_comparative_tables.py",
     "source": "FastANI", "section": "Comparative genomics",
     "appendix": False, "note": "All-pairs ANI; NO_RESULT pairs reported, not dropped."},
    {"file": "comparative_summary.json", "category": "Comparative", "producer": "build_comparative_tables.py",
     "source": "derived comparison metadata", "section": "Comparative genomics",
     "appendix": False, "note": "Run-level comparison status (pairs expected vs observed)."},

    # Proteome
    {"file": "proteome_table.tsv", "category": "Proteome", "producer": "build_proteome_table.py",
     "source": "EMBOSS pepstats", "section": "Proteome background",
     "appendix": False, "note": "Per-genome proteome statistics (pI distribution)."},
    {"file": "proteome_pi_profile.tsv", "category": "Proteome", "producer": "build_proteome_table.py",
     "source": "derived", "section": "Proteome background",
     "appendix": False, "note": "pI-bin histogram used by the proteome panel."},

    # Supporting / ancillary
    {"file": "protein_table.tsv", "category": "Supporting", "producer": "build_protein_table.py",
     "source": "Prodigal protein predictions", "section": "Cross-checks / proteome",
     "appendix": True, "note": "Protein universe; used to verify proteome protein counts."},
    {"file": "gene_table.tsv", "category": "Supporting", "producer": "build_gene_table.py",
     "source": "Prodigal gene predictions", "section": "Data catalog appendix",
     "appendix": True, "note": "Gene universe (non-CGC)."},

    # Provenance / validation
    {"file": "provenance.yml", "category": "Provenance", "producer": "PROVENANCE module",
     "source": "Nextflow provenance", "section": "Provenance",
     "appendix": False, "note": "Run block and database fingerprints; footer reads it."},
    {"file": "validation_passed.txt", "category": "Validation", "producer": "validate_canonical.py",
     "source": "canonical contract gate", "section": "Dataset & QC appendix",
     "appendix": True, "note": "Records that the canonical contract gate passed."},

    # Not produced for this run (GTDB deferred) — kept as a first-class entry so
    # the catalog can state WHY a canonical name is absent instead of silently
    # not listing it.
    {"file": "taxonomy_table.tsv", "category": "Genome", "producer": "build_taxonomy_table.py",
     "source": "GTDB-Tk", "section": "Deferred (not produced in this run)",
     "appendix": False, "note": "GTDB-Tk lineage is deferred; no taxonomy table is produced, "
     "and this is stated rather than omitted from the catalog."},
]


def load_funcscan_layer(canonical: Path) -> Optional[dict]:
    """AMP, ARG and BGC observations, per genome and enumerated."""
    def table(name):
        path = canonical / name
        return read_tsv(path) if path.is_file() else []

    tables = {}
    for key in ("amp", "arg", "bgc"):
        rows = table(f"{key}_table.tsv")
        if rows:
            tables[key] = rows
    if not tables:
        return None

    per_genome = {}
    for key, rows in tables.items():
        per_genome[key] = {}
        for row in rows:
            per_genome[key][row["genome_id"]] = per_genome[key].get(row["genome_id"], 0) + 1

    # AMP and ARG observations are features on predicted ORFs, so their
    # contig_id column carries the ORF identifier (e.g. k141_260133_1), while
    # BGC rows carry the true contig (k141_260133). The authoritative
    # ORF -> contig map is gene_table.tsv (gene_id -> seq_id), written by the
    # same Prodigal evidence path. Resolving through it means cross-layer
    # co-location compares contigs, never an ORF id against a contig id.
    gene_to_contig = {}
    for row in table("gene_table.tsv"):
        gid = row.get("gene_id")
        if gid:
            gene_to_contig[gid] = row.get("seq_id", "")

    return {"tables": tables, "per_genome": per_genome,
            "gene_to_contig": gene_to_contig}


def resolve_contig(row: dict, gene_to_contig: dict) -> str:
    """The true contig a feature row sits on, or "" when it cannot be resolved.

    AMP and ARG rows name an ORF in ``contig_id``. ``gene_table`` maps that ORF
    to its contig (``seq_id``) and is the only source used: the contig is never
    guessed from the identifier's shape, so an ORF absent from ``gene_table``
    yields an empty contig rather than an invented one. BGC rows already carry a
    contig and are not passed through here.
    """
    return gene_to_contig.get(str(row.get("contig_id") or ""), "")


def load_substrate_layer(canonical: Path) -> Optional[dict]:
    """Genome × substrate counts from dbCAN-sub."""
    path = canonical / "substrate_matrix.tsv"
    if not path.is_file():
        return None
    rows = read_tsv(path)
    if not rows:
        return None
    columns = [c for c in rows[0] if c != "genome_id"]
    return {"rows": rows, "substrates": columns}


def load_cgc_matrices(canonical: Path) -> Optional[dict]:
    """CGC summary and annotation matrices (server-side context panels)."""
    def table(name):
        path = canonical / name
        return read_tsv(path) if path.is_file() else []

    summary = table("cgc_summary_matrix.tsv")
    annotation = table("cgc_annotation_matrix.tsv")
    if not summary and not annotation:
        return None
    return {"summary": summary, "annotation": annotation}


def load_mag_inventory(canonical: Path) -> list:
    """Per-MAG provenance and status rows from mag_table.tsv.

    One row per recovered bin. In this table genome_id is the SAMPLING unit
    (the community assembly) and mag_id is the bin; the CAZyme and CGC tables
    key on the bin, so an annotation row's genome_id equals a mag_id here.
    Returned raw; the section builder performs the joins.
    """
    path = canonical / "mag_table.tsv"
    if not path.is_file():
        return []
    return read_tsv(path)


def _bin_number(mag_id: str):
    """Numeric bin index from a mag_id ending in '.<n>', else None."""
    m = re.search(r"\.(\d+)$", str(mag_id or ""))
    return int(m.group(1)) if m else None


def bin_label(mag_id: str) -> str:
    """Stable display label for one MAG: 'Bin n' when the id carries an index.

    The ordinal is read from the mag_id (not assigned), so it is deterministic
    and does not depend on sort order. An id with no numeric suffix is shown
    as-is rather than given an invented number. The mag_id is always shown
    beside the label so nothing is hidden behind the friendly name.
    """
    n = _bin_number(mag_id)
    return f"Bin {n}" if n is not None else str(mag_id or "")


MAG_TOOL_PREFIX = re.compile(r"^[A-Za-z0-9.]+-[A-Za-z0-9.]+-")


def mag_display_id(mag_id: str) -> str:
    """Readable form of a MAG identifier, for the inventory column.

    The stored id carries the assembler and binner as a two-token leading tag
    ('MEGAHIT-MetaBAT2-Guerrero_A5_10M.1'). They are the same for every bin of a
    run and add width without adding information, so they are stripped for
    display, leaving the sample and bin ('Guerrero_A5_10M.1'). Only the leading
    '<tool>-<tool>-' pair is removed, so a sample name that itself contains a
    hyphen is untouched. The full id is kept as the cell's title so the exact
    stored value stays reachable.
    """
    s = str(mag_id or "")
    m = MAG_TOOL_PREFIX.match(s)
    if m and m.end() < len(s):
        return s[m.end():]
    return s


def _validated_taxonomy(row: dict) -> str:
    """A MAG's validated taxonomy for display, or "" when none was produced.

    Only a classification that was actually assigned is returned. A deferred or
    skipped taxonomy pass (status SKIPPED, empty classification) yields "", so
    the display falls back to the bare bin label and no taxon is implied.
    """
    status = str(row.get("taxonomy_status") or "").strip().upper()
    if status in ("", "SKIPPED", "FAILED", "UNEXECUTED"):
        return ""
    cls = str(row.get("classification") or "").strip()
    return cls


def build_mag_labels(mag_rows) -> dict:
    """The single authoritative display mapping for every recovered MAG.

    Keyed by the stable machine-readable mag_id so every join keeps the raw
    identifier; the value is the label every section must display.

    Label = 'Bin n', where n is read from the mag_id's numeric suffix (never
    assigned by position), and ' · <taxonomy>' is appended only when a validated
    classification exists. Ordering is natural-numeric, so Bin 2 precedes
    Bin 10. A run with no mag_table yields {} and callers fall back to raw ids.
    """
    labels = {}
    for row in mag_rows or []:
        mid = str(row.get("mag_id") or row.get("genome_id") or "")
        if not mid:
            continue
        base = bin_label(mid)
        tax = _validated_taxonomy(row)
        labels[mid] = f"{base} · {tax}" if tax else base
    return labels


def mag_label(labels: dict, mag_id: str) -> str:
    """Display label for a mag_id, falling back to the id when unmapped.

    The fallback keeps a genome visible even if it is somehow absent from the
    manifest, rather than blanking the cell.
    """
    if not labels:
        return str(mag_id or "")
    return labels.get(str(mag_id or ""), str(mag_id or ""))


def catalog_status(canonical: Path):
    """Row-per-file report catalog, plus any produced-but-unmapped files.

    Unmapped means a canonical artifact exists (a table or the validation/
    provenance record) with no REPORT entry — a table the report would neither
    draw nor even acknowledge. That is the orphan case the catalog exists to
    catch, and it is a hard error in main().
    """
    by_file = {e["file"]: e for e in CATALOG_DEFS}
    rows = []
    for entry in CATALOG_DEFS:
        f = canonical / entry["file"]
        present = f.is_file()
        count = None
        if present:
            if entry["file"].endswith(".tsv"):
                try:
                    count = len(read_tsv(f))
                except Exception:
                    count = 0
            elif entry["file"].endswith(".json"):
                try:
                    count = len(json.loads(f.read_text()))
                except Exception:
                    count = 0
            else:
                count = sum(1 for _ in f.open())
        rows.append({**entry, "present": present, "rows": count})

    produced = sorted(
        p.name for p in canonical.iterdir()
        if p.is_file()
        and (p.name.endswith((".tsv", ".json"))
             or p.name in ("validation_passed.txt", "provenance.yml")))
    unmapped = [name for name in produced if name not in by_file]
    return rows, unmapped


# =============================================================================
# SECTION BUILDERS (server-rendered, reuse the report's CSS surface)
# =============================================================================

def _num_cell(value, extra="num"):
    if value is None or value == "":
        return f'<td class="{extra}">—</td>'
    return f'<td class="{extra}">{html.escape(str(value))}</td>'


def _text_cell(value, title=None):
    """A prose or label cell. title carries the raw value a display label hides."""
    attr = f' title="{html.escape(str(title))}"' if title not in (None, "") else ""
    return (f"<td{attr}>"
            f'{html.escape(str(value)) if value not in (None, "") else "—"}</td>')


def _id_cell(value, title=None):
    """Long identifiers (feature/contig ids) — mono, cappable width, ellipsis."""
    attr = f' title="{html.escape(str(title))}"' if title not in (None, "") else ""
    if value in (None, ""):
        return f'<td class="code-cell"{attr}>—</td>'
    return f'<td class="code-cell"{attr}>{html.escape(str(value))}</td>'


def _humanize(col: str) -> str:
    """Snake-case token -> a plain-language header, without abbreviations.

    Used for column names that arrive raw from canonical TSV files (the CGC
    summary matrix, FUNCScan fields) so a header never shows an underscored
    code or a cut word.
    """
    tokens = col.split("_")
    words = []
    for t in tokens:
        if t == "n":
            words.append("number")
        elif t in ("cgc", "cgcs"):
            words.append("CAZyme gene clusters" if t == "cgcs" else "CAZyme gene cluster")
        elif t == "tc":
            words.append("transporters")
        elif t == "tf":
            words.append("transcription factors")
        elif t == "stp":
            words.append("signal transduction proteins")
        elif t == "bp":
            words.append("(bp)")
        elif t in ("pct", "percent"):
            words.append("(%)")
        elif t in ("id",):
            words.append("identifier")
        elif t == "mean":
            words.append("mean")
        elif t == "median":
            words.append("median")
        elif t == "min":
            words.append("minimum")
        elif t == "max":
            words.append("maximum")
        elif t == "total":
            words.append("total")
        elif t == "genome":
            words.append("Genome")
        elif t == "gene":
            words.append("Gene")
        else:
            words.append(t)
    s = " ".join(w for w in words if w)
    if not s.startswith("Genome"):
        s = s[:1].upper() + s[1:]
    return s


def _sec(sec_id: str, acc: str, kicker: str, title: str, badge: str = "") -> str:
    """Open a section bound to a domain accent (--acc) with the new chrome."""
    return (f'<section id="{sec_id}" style="--acc:var(--{acc})">'
            f'<div class="sec-head"><div class="sec-rule"></div><div>'
            f'<p class="sec-kicker">{kicker}</p>'
            f'<h2>{title}{badge}</h2></div></div>')


def _qcard(question: str, why: str, evidence: str) -> str:
    """A concise, centred interpretation panel for the section.

    The first line is the section's key interpretation — a plain statement of
    what the section establishes — with the supporting rationale and the exact
    evidence beneath it. All three lines are centred so the panel reads as one
    block rather than a left-ranged form.
    """
    return (f'<div class="qcard">'
            f'<div class="q-label">Key interpretation</div>'
            f'<div class="q-text">{html.escape(question)}</div>'
            f'<div class="q-why">{html.escape(why)}</div>'
            f'<div class="q-evidence">{html.escape(evidence)}</div></div>')


def _tbl(container_id: str, headers, body_rows: str,
         max_h: str = "lg", table_cls: str = "", colgroup: str = "",
         sortable: bool = False) -> str:
    """One unified table: .tbl-wrap + table.tbl, numeric headers aligned right.

    headers is an iterable of (label, is_numeric). body_rows is pre-rendered
    <tr> HTML where numeric cells already carry class="num". table_cls adds a
    class to the table (e.g. "tbl-fixed" to constrain very wide content).
    colgroup, when given, is a pre-rendered <colgroup> that sets per-column
    widths so columns are sized by content instead of equally.
    sortable makes the header row click-sortable in place, for the server-built
    observation tables where the rows are already in the DOM.
    """
    def _th(i, h, num, sortnum=None):
        cls = ' class="num"' if num else ""
        if not sortable:
            return f"<th{cls}>{html.escape(h)}</th>"
        n = ' data-num="1"' if (num if sortnum is None else sortnum) else ""
        return (f'<th{cls} data-sort="{i}"{n} title="Click to sort">'
                f'{html.escape(h)}<span class="sortcue"></span></th>')

    head = "".join(_th(i, *hdr) for i, hdr in enumerate(headers))
    cls = {"lg": "max-h-lg", "sm": "max-h-sm", "none": "max-h-none"}[max_h]
    tbl_cls = f"tbl {table_cls}".strip()
    sized = " tbl-sized" if colgroup else ""
    if sortable:
        tbl_cls += " tbl-sortable"
    return (f'<div class="tbl-wrap {cls}{sized}" id="{container_id}">'
            f'<table class="{tbl_cls}">{colgroup}<thead><tr>{head}</tr></thead>'
            f'<tbody>{body_rows}</tbody></table></div>')


def _colpicker(container_id: str, headers, populated=None) -> str:
    """A column show/hide chooser for one table, in the MultiQC idiom.

    Observation tables here carry a dozen-plus columns and no single subset is
    right for every reader, so the columns a reader cannot use should cost them
    nothing to remove. State is per table and lives only in the DOM: `populated`
    gives the number of rows carrying a real value, which is what makes a
    mostly-empty column worth switching off in the first place.
    """
    if not headers:
        return ""
    items = []
    for i, hdr in enumerate(headers):
        # headers may carry a third element (the sort-numeric flag), which the
        # chooser has no use for.
        label = hdr[0]
        n = f'<span class="cp-count">{populated[i]}</span>' if populated else ""
        items.append(
            f'<label><input type="checkbox" checked data-col="{i}" '
            f'onchange="colToggle(\'{container_id}\',{i},this.checked)">'
            f'<span>{html.escape(label)}</span>{n}</label>')
    return (f'<details class="colpick" data-for="{container_id}"><summary>Columns '
            f'({len(headers)}/{len(headers)})</summary>'
            f'<div class="colpick-menu">'
            f'<div class="cp-hint">Untick to hide. The download always carries '
            f'every column, whatever is hidden here.</div>'
            f'{"".join(items)}</div></details>')


def companion_reports(canonical: Path, output: Path) -> List[dict]:
    """The other reports this run produced, as links relative to `output`.

    This report covers the CAZyme story only, so a reader who wants assembly
    quality, MAG recovery or the pass/fail gate has to leave it. Rather than
    leave them to guess, index the sibling reports the run actually wrote.

    Paths are made relative to the OUTPUT file, not to the canonical directory,
    because the two are usually not siblings: a report written to /tmp cannot
    reach the run with a hard-coded ../multiqc link. A companion that does not
    exist is omitted rather than linked, so the index never offers a dead link.
    """
    run = canonical.parent                      # .../results/{canonical,multiqc}
    out_dir = output.resolve().parent
    # The pipeline_info artifacts carry a run timestamp, so they are matched by
    # prefix and the newest one wins.
    info = run / "pipeline_info"

    def _latest(prefix):
        hits = sorted(info.glob(f"{prefix}_*.html")) if info.is_dir() else []
        return hits[-1] if hits else None

    wanted = [
        ("multiqc", "MultiQC report",
         "Assembly and genome quality, MAG recovery and the pass/fail gate",
         run / "multiqc" / "multiqc_report.html"),
        ("pipeline", "Pipeline execution report",
         "Per-process execution, exit status and resource use",
         _latest("execution_report")),
        ("dag", "Pipeline DAG",
         "The resolved task graph Nextflow executed",
         _latest("pipeline_dag")),
    ]

    out = []
    for key, title, blurb, path in wanted:
        if not path or not path.is_file():
            continue
        try:
            href = os.path.relpath(path.resolve(), out_dir)
        except ValueError:
            continue                              # different drive on Windows
        if href.startswith(".."):
            # Above the report's own tree: only worth offering when it stays
            # within a couple of levels, otherwise the link is a dead end the
            # reader cannot resolve by eye.
            if href.count(os.pardir) > 2:
                continue
        out.append({"key": key, "title": title, "blurb": blurb,
                    "href": Path(href).as_posix()})
    return out


def companion_index_html(reports: List[dict]) -> str:
    """The companion-report block, or "" when the run produced no siblings."""
    if not reports:
        return ""
    items = "".join(
        f'<li><a href="{html.escape(r["href"])}">{html.escape(r["title"])}</a>'
        f'<span>{html.escape(r["blurb"])}</span></li>' for r in reports)
    return (f'<div class="companions"><p class="companions-lead">'
            f'<b>Other reports from this run.</b> This one covers the CAZyme '
            f'story only; the companion reports hold the rest of the evidence.</p>'
            f'<ul class="companion-list">{items}</ul></div>')


def _has_values(rows, col):
    """True when at least one row carries a real value in `col`.

    A canonical FUNCScan column can be declared in the schema and still be
    empty for every row of a given run — peptide_name, prob_macrel and
    coverage_depth are all routinely like that. Rendering those as a column of
    em-dashes is noise that reads as missing work, so columns with no value at
    all are dropped and named in the note instead.
    """
    for r in rows:
        v = r.get(col)
        if v is None:
            continue
        s = str(v).strip()
        if s and s not in ("NA", "na", "N/A", "None", "null", "-", "nan"):
            return True
    return False


def _colgroup(columns):
    """Proportional <colgroup> for a table, from measured column content.

    table-layout:fixed divides width equally, so a three-letter gene symbol
    ends up as wide as a paragraph-long gene name and the symbol wraps into a
    vertical stack. Each column is instead sized from what it actually holds —
    its longest value, discounted for a wrapping column, which can break at any
    character — and the result is normalised to 100%.

    `columns` is a list of (longest_value_len, longest_word_len, wraps) in
    display order, where `wraps` marks a column whose cells may break across
    lines.
    """
    if not columns:
        return ""
    weights = []
    for text_len, word_len, wraps in columns:
        if wraps:
            # A wrapping column breaks at any character, so its longest single
            # token is not a width driver -- one pathological value would claim
            # a third of the table. Size it on the prose, and cap it so no
            # wrapping column can crowd out the short ones beside it.
            weights.append(min(max(text_len * 0.40, 9.0), 30.0) + 6)
        else:
            weights.append(max(text_len, 5) * 0.50 + 8)
    total = sum(weights) or 1.0
    # Rounding each column independently lets the percentages sum to slightly
    # over 100%, and Chrome's fixed layout adds a sub-1% overhang of its own,
    # either of which is enough to provoke a horizontal scrollbar on a table
    # that in fact fits. The last column absorbs the remainder and the whole
    # group is held just under 100%, which shows as a hairline gutter rather
    # than a scrollbar.
    budget = 99.4
    pcts = [round(budget * w / total, 3) for w in weights]
    pcts[-1] = round(budget - sum(pcts[:-1]), 3)
    cols = "".join(f'<col style="width:{p}%">' for p in pcts)
    return f"<colgroup>{cols}</colgroup>"


def _dl_buttons(container_id: str, stem: str, *extra: str) -> str:
    """TSV + CSV download buttons for a rendered table (plus any extra buttons)."""
    tsv = (f'<button class="dl primary" onclick="exportTable('
           f'\'{container_id}\',\'archeaflow_\'+G.run_id+\'_{stem}.tsv\')">'
           f'Download TSV</button>')
    csv = (f'<button class="dl primary" onclick="exportTableCSV('
           f'\'{container_id}\',\'archeaflow_\'+G.run_id+\'_{stem}.csv\')">'
           f'Download CSV</button>')
    return f'<div class="panel-actions">{tsv}{csv}{"".join(extra)}</div>'


def build_proteome_section(proteome: Optional[dict], mag_labels=None) -> str:
    """Real Proteome section: server-rendered pI histogram + stats table.

    The histogram is drawn server-side as an <svg> because the proteome layer is
    genome-resolved and static — there is no interactive tier to justify a
    client graph. Overlaid polylines of fraction-of-proteins per pI bin put the
    six proteome backgrounds on one scale.
    """
    if not proteome:
        return ""
    mag_labels = mag_labels or {}
    genomes = proteome["genomes"]
    summary = proteome["summary"]
    profile = proteome["profile"]
    if not profile:
        return build_proteome_stats_section(genomes, summary, mag_labels)

    colors = ["#2c7fb8", "#c51b7d", "#0f766e", "#7a8a2b", "#6d4c9f", "#3a7d44"]
    color_of = {g: colors[i % len(colors)] for i, g in enumerate(genomes)}

    # The distribution is drawn client-side (renderPIExt) so it can carry a
    # hover readout; the container below is where the SVG mounts. Colors are a
    # literal palette — never CSS variables — so the PNG/SVG export rasterises
    # correctly (a var() reference does not resolve when an SVG is exported).
    svg_host = ('<div id="pihist" role="img" aria-label="Fraction of predicted '
                'proteins per isoelectric-point bin, per genome"></div>')

    legend = "".join(
        f'<span title="{html.escape(g)}"><i style="background:{color_of[g]}"></i>'
        f'{html.escape(mag_label(mag_labels, g))}'
        f'<b style="margin-left:.3rem">{summary[g]["median_pI"]:.1f}</b></span>'
        for g in genomes)

    acidic = sum(1 for g in genomes
                 if summary[g]["pi_below_5_fraction"] is not None
                 and summary[g]["pi_below_5_fraction"] > 0.5)
    acid_genomes = ", ".join(
        f"{mag_label(mag_labels, g)} (median {summary[g]['median_pI']:.2f}, "
        f"{summary[g]['pi_below_5_fraction'] * 100:.0f}% below isoelectric point 5)"
        for g in genomes
        if summary[g]["pi_below_5_fraction"] is not None
        and summary[g]["pi_below_5_fraction"] > 0.5)
    neutral_genomes = ", ".join(
        mag_label(mag_labels, g) for g in genomes
        if summary[g]["pi_below_5_fraction"] is not None
        and summary[g]["pi_below_5_fraction"] <= 0.5)

    stats_headers = [("Bin", False), ("Protein count", True),
                     ("Median isoelectric point", True),
                     ("Mean isoelectric point", True),
                     ("Proteins below isoelectric point 5 (%)", True),
                     ("Acidic residues — aspartate + glutamate (%)", True),
                     ("Basic residues (%)", True),
                     ("Lysine residues (%)", True),
                     ("Arginine : lysine ratio", True),
                     ("Asparagine + glutamine fraction (%)", True),
                     ("Isoelectric point method", False)]
    stats_body = "".join(
        "<tr>" + _text_cell(mag_label(mag_labels, g), title=g)
        + _num_cell(summary[g]["n_proteins"])
        + _num_cell(f"{summary[g]['median_pI']:.2f}" if summary[g]["median_pI"] is not None else "")
        + _num_cell(f"{summary[g]['mean_pI']:.2f}" if summary[g]["mean_pI"] is not None else "")
        + _num_cell(f"{summary[g]['pi_below_5_fraction']:.3f}" if summary[g]["pi_below_5_fraction"] is not None else "")
        + _num_cell(f"{summary[g]['acidic_fraction']:.3f}" if summary[g]["acidic_fraction"] is not None else "")
        + _num_cell(f"{summary[g]['basic_fraction']:.3f}" if summary[g]["basic_fraction"] is not None else "")
        + _num_cell(f"{summary[g]['lysine_fraction']:.3f}" if summary[g]["lysine_fraction"] is not None else "")
        + _num_cell(f"{summary[g]['r_k_ratio']:.2f}" if summary[g]["r_k_ratio"] is not None else "")
        + _num_cell(f"{summary[g]['asn_gln_fraction']:.3f}" if summary[g]["asn_gln_fraction"] is not None else "")
        + _text_cell(summary[g]["pi_method"] or "—")
        + "</tr>" for g in genomes)

    export_svg = ('<button class="dl" onclick="exportFigureSVG(\'pihist\','
                  '\'archeaflow_\'+G.run_id+\'_pi_histogram\')">Download SVG</button>')
    export_png = ('<button class="dl" onclick="exportFigurePNG(\'pihist\','
                  '\'archeaflow_\'+G.run_id+\'_pi_histogram\')">Download PNG</button>')

    signature = ""
    if acid_genomes:
        signature = (f'<div class="tierbox"><b>An acidic proteome.</b> '
                     f'{acidic} of {len(genomes)} genomes carry more than half '
                     f'of their proteins below isoelectric point 5: {acid_genomes}. '
                     f'An excess of acidic residues (aspartate/glutamate) is the '
                     f'signature of organisms that accumulate molar KCl — the '
                     f'surface remains hydrated where a neutral proteome would '
                     f'aggregate. The CAZymes and sulfatases elsewhere in this '
                     f'report sit in that background; they are not necessarily '
                     f'acidic themselves.</div>')
    if neutral_genomes:
        signature += (f'<div class="tierbox" style="border-left-color:var(--acc-proteome)">'
                      f'<b>Not all genomes share it.</b> {neutral_genomes} show a '
                      f'neutral proteome background (fraction below isoelectric point '
                      f'5 at or below 50%). A proteome-level signal should therefore '
                      f'not be assumed uniform across the dataset.</div>')

    return f"""
{_sec("proteome", "acc-proteome", "Proteome", "Proteome background",
      '<span class="badge badge-annotation">Annotation</span><span class="badge badge-derived">Derived metric</span>')}
  {_qcard("The CAZymes and sulfatases sit in a proteome background that this section characterises per bin.",
          "Extremely halophilic archaea accumulate molar KCl rather than excluding it, so cytoplasmic proteins carry a systematic excess of acidic residues to stay hydrated. If so, the whole enzyme inventory — including CAZymes — operates in an acidic background.",
          "Evidence: proteome_table.tsv (EMBOSS pepstats, per genome) and proteome_pi_profile.tsv (pI-bin histogram). This layer is genome-resolved, not gene-resolved: a specific CAZyme's own pI is a question these tables cannot answer.")}
  <div class="panel-actions">
    {export_svg}
    {export_png}
  </div>
  <div class="tbl-wrap max-h-none"><div class="heat-surface" style="padding:.4rem">{svg_host}</div></div>
  <p class="note" style="margin-top:6px">Hover for an exact readout; the
    vertical line marks isoelectric point 5 — the acidic threshold.</p>
  <div class="legend" aria-label="Genome isoelectric-point distributions">{legend}</div>
  {signature}
  {_dl_buttons("proteomebody", "proteome_stats")}
  {_tbl("proteomebody", stats_headers, stats_body, max_h="none")}
  <div class="source-strip">
    <span class="source-chip">Source: proteome_table.tsv + proteome_pi_profile.tsv</span>
    <span class="source-chip muted">pepstats isoelectric-point method: {html.escape(proteome.get("pi_method") or "unstated")}</span>
  </div>
</section>
"""


def build_proteome_stats_section(genomes, summary, mag_labels=None) -> str:
    """Fallback: summary-only proteome table when the pI profile is absent."""
    mag_labels = mag_labels or {}
    headers = [("Bin", False), ("Protein count", True),
               ("Median isoelectric point", True),
               ("Mean isoelectric point", True),
               ("Proteins below isoelectric point 5 (%)", True),
               ("Acidic residues — aspartate + glutamate (%)", True),
               ("Basic residues (%)", True),
               ("Arginine : lysine ratio", True),
               ("Asparagine + glutamine fraction (%)", True)]
    body = "".join(
        "<tr>" + _text_cell(mag_label(mag_labels, g), title=g)
        + _num_cell(summary[g]["n_proteins"])
        + _num_cell(f"{summary[g]['median_pI']:.2f}" if summary[g]["median_pI"] is not None else "")
        + _num_cell(f"{summary[g]['mean_pI']:.2f}" if summary[g]["mean_pI"] is not None else "")
        + _num_cell(f"{summary[g]['pi_below_5_fraction']:.3f}" if summary[g]["pi_below_5_fraction"] is not None else "")
        + _num_cell(f"{summary[g]['acidic_fraction']:.3f}" if summary[g]["acidic_fraction"] is not None else "")
        + _num_cell(f"{summary[g]['basic_fraction']:.3f}" if summary[g]["basic_fraction"] is not None else "")
        + _num_cell(f"{summary[g]['r_k_ratio']:.2f}" if summary[g]["r_k_ratio"] is not None else "")
        + _num_cell(f"{summary[g]['asn_gln_fraction']:.3f}" if summary[g]["asn_gln_fraction"] is not None else "")
        + "</tr>" for g in genomes)
    return f"""
{_sec("proteome", "acc-proteome", "Proteome", "Proteome background",
      '<span class="badge badge-derived">Derived metric</span>')}
  {_qcard("The CAZymes and sulfatases sit in a proteome background described here by per-bin statistics.",
          "Genome-level isoelectric-point statistics describe the background the enzyme inventory operates in; they cannot describe an individual gene.",
          "Evidence: proteome_table.tsv (EMBOSS pepstats). The pI-bin histogram file is absent in this canonical directory, so only the summary is shown.")}
  {_dl_buttons("proteomebody", "proteome_stats")}
  {_tbl("proteomebody", headers, body, max_h="none")}
  <div class="source-strip">
    <span class="source-chip">Source: proteome_table.tsv</span>
    <span class="source-chip muted">isoelectric-point method: {html.escape(genomes[0] and (summary[genomes[0]].get("pi_method") or "unstated"))}</span>
  </div>
</section>
"""


def build_mag_inventory_section(mag_rows, cazyme, clusters, proteome=None,
                                mag_labels=None) -> str:
    """The authoritative inventory of every recovered MAG in this run.

    Why it exists: the annotation tables key on the bin, so a MAG with no CAZyme
    observation is simply absent from cazyme_table and would otherwise vanish
    without a trace. Without this panel the repertoire silently reports fewer
    genomes than were recovered, and 'no CAZyme' is indistinguishable from 'not
    evaluated'. Every recovered bin is listed, with its CAZyme and cluster
    coverage and its taxonomy status, so the difference is explicit.
    """
    if not mag_rows:
        return ""

    mag_labels = mag_labels or build_mag_labels(mag_rows)

    res = (cazyme or {}).get("tiers", {}).get("resolved", {}).get("total", {})
    con = (cazyme or {}).get("tiers", {}).get("consensus", {}).get("total", {})
    uncl = (cazyme or {}).get("unclassified", {})
    cgc_counts = Counter(c.get("genome_id") for c in (clusters or []))
    summary = (proteome or {}).get("summary", {})

    def sort_key(r):
        n = _bin_number(r.get("mag_id"))
        return (n is None, n if n is not None else 0, str(r.get("mag_id") or ""))

    ordered = sorted(mag_rows, key=sort_key)

    body_rows = []
    n_with_cazyme = n_with_cluster = n_with_proteome = 0
    for r in ordered:
        mid = r.get("mag_id") or r.get("genome_id") or ""
        c_con, c_res = con.get(mid, 0), res.get(mid, 0)
        c_un = uncl.get(mid, 0)
        n_cluster = cgc_counts.get(mid, 0)
        n_prot = summary.get(mid, {}).get("n_proteins")
        # "At least one CAZyme observation" means any row in cazyme_table,
        # classified or not. Testing the resolved count instead would miss a
        # bin whose only observations are unclassified — it would be reported
        # as absent from the CAZyme layer while its Unclassified cell is non-zero.
        if c_res or c_un:
            n_with_cazyme += 1
        if n_cluster:
            n_with_cluster += 1
        if n_prot:
            n_with_proteome += 1
        tax = (r.get("taxonomy_status") or "").strip() or "—"
        mag_id_cell = ('<td class="code-cell" title="' + html.escape(str(mid)) + '">'
                       + html.escape(mag_display_id(mid)) + "</td>")
        body_rows.append(
            "<tr>" + _text_cell(mag_label(mag_labels, mid), title=mid) + mag_id_cell
            + _num_cell(c_res) + _num_cell(c_con) + _num_cell(c_un)
            + _num_cell(n_cluster)
            + _num_cell(n_prot if n_prot is not None else "")
            + _num_cell(r.get("completeness", ""))
            + _num_cell(r.get("contamination", ""))
            + _text_cell(tax) + "</tr>")

    total = len(ordered)
    tax_states = Counter((r.get("taxonomy_status") or "").strip() or "—"
                         for r in ordered)
    tax_note = ", ".join(f"{html.escape(k)} ({v})" for k, v in tax_states.most_common())
    headers = [("Bin", False), ("MAG identifier", False),
               ("CAZyme (resolved)", True), ("CAZyme (consensus)", True),
               ("Unclassified", True), ("Gene clusters", True),
               ("Proteins", True), ("Completeness (%)", True),
               ("Contamination (%)", True), ("Taxonomy status", False)]
    body = "".join(body_rows)

    return f"""
{_sec("maginventory", "acc-genomes", "MAGs", "MAG inventory",
      '<span class="badge badge-annotation">Annotation</span><span class="badge badge-derived">Derived metric</span>')}
  {_qcard("Every recovered bin is listed, so a bin that carries no carbohydrate machinery is visible rather than missing.",
          "Annotation tables key on the bin, so a recovered MAG with no CAZyme observation does not appear in cazyme_table at all. Listing every bin makes 'absent from the CAZyme layer' distinguishable from 'evaluated and found to have none'.",
          "Evidence: mag_table.tsv (bin identity, taxonomy status) joined to cazyme_table.tsv and cgc_gene_table.tsv on the bin id, and to proteome_table.tsv for protein counts.")}
  <div class="tierbox">
    <b>{total} MAGs recovered.</b> {n_with_cazyme} carry at least one CAZyme
    observation, {n_with_cluster} carry at least one CAZyme gene cluster, and
    {n_with_proteome} carry a predicted proteome. A bin absent from the CAZyme
    counts below was recovered but contributed no CAZyme observation — it is not
    a zero entered by hand.
  </div>
  <div class="panel-actions">
    <button class="dl primary" onclick="exportTable('maginvbody','archeaflow_'+G.run_id+'_mag_inventory.tsv')">Download TSV</button>
    <button class="dl primary" onclick="exportTableCSV('maginvbody','archeaflow_'+G.run_id+'_mag_inventory.csv')">Download CSV</button>
  </div>
  {_tbl("maginvbody", headers, body, max_h="lg", sortable=True)}
  <p class="note" style="margin-top:6px">"Bin n" is read from the MAG
    identifier's numeric suffix and is deterministic; the full identifier is
    shown beside it. Completeness and contamination are the checker's per-bin
    calls; the full assembly-QC detail lives in the
    <span class="mono">MultiQC</span> report. Taxonomy status for this run:
    {tax_note}.</p>
</section>
"""


def build_funcscan_section(layer: Optional[dict], mag_labels=None) -> str:
    if not layer:
        return ""
    mag_labels = mag_labels or {}
    labels = {
        "amp": ("Antimicrobial peptides", "AMP"),
        "arg": ("Antimicrobial-resistance genes", "ARG"),
        "bgc": ("Biosynthetic gene clusters", "BGC"),
    }
    OBS_LABELS = {
        "genome_id": "Genome", "feature_id": "Feature", "contig_id": "Contig",
        "gene_id": "Gene", "category": "Category", "status": "Status",
        "peptide_name": "Peptide name", "peptide_family": "Peptide family",
        "prob_macrel": "Macrel probability", "prob_neubi": "Neubi probability",
        "prob_ampir": "AMPir probability", "prob_amplify": "AMPlyfy probability",
        "_tool_agreement": "Tool agreement",
        "pident": "Sequence identity (%)", "evalue_hmmer": "HMMER full-sequence E-value",
        "gene_symbol": "Gene symbol", "gene_name": "Gene name",
        "resistance_mechanism": "Resistance mechanism",
        "reference_database_name": "Reference database",
        "reference_database_version": "Reference database version",
        "sequence_identity": "Sequence identity (%)",
        "coverage_percentage": "Coverage (%)", "coverage_depth": "Coverage depth",
        "coverage_ratio": "Coverage ratio",
        "product_class": "Product class", "prediction_tool": "Prediction tool",
        "bgc_probability": "BGC probability",
        "bgc_complete": "Complete on contig (Yes/No)",
        "bgc_length": "Cluster length (bp)", "mibig_id": "MIBiG identifier",
        "source_tool": "Source tool",
        "start": "Start (bp)", "end": "End (bp)",
    }
    gene_to_contig = layer.get("gene_to_contig") or {}
    blocks = []
    for key, (title, chip) in labels.items():
        if key not in layer["tables"]:
            continue

        # AMP rows name an ORF in contig_id, so the column is labelled for what
        # it holds and the true contig is derived beside it. ARG and BGC keep
        # the plain "Contig" label. label_of is the single source for headers,
        # the chooser and the "not shown" note.
        def label_of(col, _key=key):
            if _key == "amp" and col == "contig_id":
                return "Feature / ORF"
            if _key == "amp" and col == "_derived_contig":
                return "Contig"
            return OBS_LABELS.get(col, _humanize(col))

        rows = layer["tables"][key]
        per = layer["per_genome"][key]
        n_obs = len(rows)
        n_genomes = len(per)
        count_rows = "".join(
            "<tr>" + _text_cell(mag_label(mag_labels, g), title=g)
            + _num_cell(per[g]) + "</tr>"
            for g in sorted(per))
        columns = sorted({c for r in rows for c in r})
        if key == "amp":
            # contig_id is the co-location key the reconciliation section counts
            # on, so it is shown rather than summarised. Without it a reader
            # cannot check any AMP co-location claim against the row it came
            # from. It is also the widest value in the table (contig names run
            # to ~36 chars), so it is an id column and gets the wrap treatment.
            show = ["genome_id", "feature_id", "contig_id", "category", "status",
                    "peptide_name",
                    "peptide_family", "prob_macrel", "prob_neubi", "prob_ampir",
                    "prob_amplify", "pident", "evalue_hmmer", "source_tool"]
        elif key == "arg":
            show = ["genome_id", "feature_id", "status", "gene_symbol", "gene_name",
                    "resistance_mechanism", "reference_database_name",
                    "reference_database_version", "sequence_identity",
                    "coverage_percentage", "coverage_depth", "coverage_ratio",
                    "source_tool"]
        else:
            show = ["genome_id", "feature_id", "status", "product_class",
                    "prediction_tool", "bgc_probability", "bgc_complete",
                    "bgc_length", "mibig_id", "source_tool"]
        show = [c for c in show if c in columns]
        text_cols = {"genome_id", "status", "peptide_name", "peptide_family",
                     "_tool_agreement",
                     "gene_symbol", "gene_name", "resistance_mechanism",
                     "reference_database_name", "reference_database_version",
                     "product_class", "prediction_tool",
                     "source_tool", "category"}
        id_cols = {"feature_id", "contig_id", "_derived_contig", "mibig_id"}
        count_headers = [("Bin", False), ("Count", True)]
        shown = len(rows)

        # Long free-text fields get a wrapping class so a phrase like
        # "small multidrug resistance (SMR) antibiotic efflux pump" breaks
        # across lines instead of forcing the whole table wider.
        #
        # gene_symbol is here for a different reason: most symbols are short
        # (qacG, tetC) and are unaffected, but some are one unbreakable token
        # with no space to break on -- ADP-RIBOSYLATING_TRANSFERASE_ARR is 34
        # characters of it. A column that cannot break at all overflows its
        # own width by the difference and drags a scrollbar onto a table that
        # would otherwise fit, so those cells are allowed to break anywhere.
        wide = {"gene_name", "gene_symbol", "resistance_mechanism",
                "reference_database_name",
                "reference_database_version", "product_class", "prediction_tool",
                "pfam_domains"}

        # A derived column, so it is added to the display list and to each row
        # here rather than existing in the canonical table.
        disp_rows = rows
        gene_name_note = ""
        if key == "arg":
            # FUNCScan writes some gene_name values as a pipe-delimited
            # composite key rather than prose:
            #   <accession>|FEATURES|<gene>|<drug class>|<gene>
            # Field 3 and field 5 are the gene name in every observed row, and
            # field 4 is a drug class that the row's own resistance_mechanism
            # column leaves empty. Printed raw, the cell reads as a run-on
            # identifier and the drug class is invisible.
            #
            # So the display value is the human-readable part, and the drug
            # class is promoted into resistance_mechanism where that column is
            # empty -- not over a value the source already supplied. The raw
            # composite is kept in a title attribute, so nothing is lost and
            # the download still carries exactly what the source wrote.
            #
            # This has to run BEFORE the empty-column pruning below: a run whose
            # resistance_mechanism is empty in every source row would otherwise
            # have the column dropped, taking the promoted drug class with it.
            piped = [r for r in rows if "|" in str(r.get("gene_name") or "")]
            if piped:
                def _split_arg(v):
                    parts = str(v or "").split("|")
                    if len(parts) == 5 and parts[1] == "FEATURES":
                        return parts[2], parts[3]
                    return str(v or ""), None
                norm = []
                for r in rows:
                    name, drug = _split_arg(r.get("gene_name"))
                    row = dict(r, _raw_gene_name=str(r.get("gene_name") or ""))
                    if name:
                        row["gene_name"] = name
                    if drug and not str(r.get("resistance_mechanism") or "").strip():
                        row["resistance_mechanism"] = drug
                    norm.append(row)
                disp_rows = norm
                n_distinct = len({r["_raw_gene_name"] for r in norm
                                  if "|" in r["_raw_gene_name"]})
                gene_name_note = (
                    f" {len(piped)} of {shown} rows carry a pipe-delimited "
                    f"composite gene identifier from the source; those cells "
                    f"show the gene name and the source's drug class, with the "
                    f"raw value on hover ({n_distinct} distinct raw values).")

        if key == "arg":
            # Some source rows carry the literal string "undefined" in
            # gene_name, where the upstream annotator had no name to write.
            # Printed as-is it reads as a gene actually called "undefined";
            # shown as an explicit marker instead, with the raw token kept in a
            # title attribute so the export still carries what the source wrote.
            literal = [r for r in disp_rows
                       if str(r.get("gene_name") or "").strip().lower() == "undefined"]
            if literal:
                disp_rows = [dict(r, _undefined_gene_name=True)
                             if str(r.get("gene_name") or "").strip().lower() == "undefined"
                             else r for r in disp_rows]
                gene_name_note += (
                    f" {len(literal)} of {shown} rows have no gene name in the "
                    f"source, which wrote the literal 'undefined'; those cells "
                    f"show a source-artifact marker rather than that token.")

        # Drop columns the schema declares but this run never populated. They
        # are named in the note below instead of rendering as a wall of em-dashes.
        # Pruning reads the display rows, so a value the report derived above
        # counts as populated.
        dropped = [c for c in show if not _has_values(disp_rows, c)]
        show = [c for c in show if c not in dropped]

        if key == "amp" and "prob_ampir" in show and "prob_amplify" in show:
            # FUNCScan writes some gene_name values as a pipe-delimited
            # composite key rather than prose:
            #   <accession>|FEATURES|<gene>|<drug class>|<gene>
            # Field 3 and field 5 are the gene name in every observed row, and
            # field 4 is a drug class that the row's own resistance_mechanism
            # column leaves empty. Printed raw, the cell reads as a run-on
            # identifier and the drug class is invisible.
            #
            # So the display value is the human-readable part, and the drug
            # class is promoted into resistance_mechanism where that column is
            # empty -- not over a value the source already supplied. The raw
            # composite is kept in a title attribute, so nothing is lost and
            # the download still carries exactly what the source wrote.
            piped = [r for r in rows if "|" in str(r.get("gene_name") or "")]
            if piped:
                def _split_arg(v):
                    parts = str(v or "").split("|")
                    if len(parts) == 5 and parts[1] == "FEATURES":
                        return parts[2], parts[3]
                    return str(v or ""), None
                norm = []
                for r in rows:
                    name, drug = _split_arg(r.get("gene_name"))
                    row = dict(r, _raw_gene_name=str(r.get("gene_name") or ""))
                    if name:
                        row["gene_name"] = name
                    if drug and not str(r.get("resistance_mechanism") or "").strip():
                        row["resistance_mechanism"] = drug
                    norm.append(row)
                disp_rows = norm
                n_distinct = len({r["_raw_gene_name"] for r in norm
                                  if "|" in r["_raw_gene_name"]})
                gene_name_note = (
                    f" {len(piped)} of {shown} rows carry a pipe-delimited "
                    f"composite gene identifier from the source; those cells "
                    f"show the gene name and the source's drug class, with the "
                    f"raw value on hover ({n_distinct} distinct raw values).")
        if key == "amp" and "prob_ampir" in show and "prob_amplify" in show:
            def _agree(a, b):
                try:
                    a = float(a)
                except (TypeError, ValueError):
                    a = None
                try:
                    b = float(b)
                except (TypeError, ValueError):
                    b = None
                if a is None or b is None:
                    return "not scored by both tools"
                n = (a >= 0.5) + (b >= 0.5)
                return ("both tools confident" if n == 2
                        else "one tool confident" if n == 1
                        else "neither tool confident")
            # Chain off disp_rows so a later normalisation is not discarded.
            disp_rows = [dict(r, _tool_agreement=_agree(r.get("prob_ampir"),
                                                        r.get("prob_amplify")))
                         for r in disp_rows]
            show = list(show)
            show.insert(show.index("prob_amplify") + 1, "_tool_agreement")

        if key == "amp" and "contig_id" in show:
            # contig_id carries the ORF; the true contig is derived beside it so
            # the co-location claim below is checkable against a real contig.
            # Only added when at least one row resolves, so an all-empty
            # derivation does not reintroduce the column the pruning removed.
            resolved = [resolve_contig(r, gene_to_contig) for r in disp_rows]
            if any(resolved):
                disp_rows = [dict(r, _derived_contig=v)
                             for r, v in zip(disp_rows, resolved)]
                show = list(show)
                show.insert(show.index("contig_id") + 1, "_derived_contig")

        # A column sorts numerically only when its real values actually parse as
        # numbers. The header's right-alignment flag cannot be reused for this:
        # it is "not a text column", which is also true of identifier columns
        # like feature_id, and sorting a run of those as numbers would silently
        # collapse them all to the missing-value branch.
        def _numeric_column(c):
            vals = [str(r.get(c) or "").strip() for r in disp_rows]
            vals = [v for v in vals
                    if v and v not in ("NA", "na", "N/A", "None", "null", "-", "nan")]
            if not vals:
                return False
            def _p(v):
                try:
                    float(v)
                    return True
                except ValueError:
                    return False
            return sum(1 for v in vals if _p(v)) >= 0.8 * len(vals)

        obs_headers = [(label_of(c), c not in text_cols)
                       for c in show]
        # These observation tables are always built sortable, so carry the
        # data-derived numeric flag alongside the right-alignment flag.
        obs_headers = [(label, right, _numeric_column(c) if right else False)
                       for (label, right), c in zip(obs_headers, show)]
        wrap_headers = [c in wide and c in show for c in show]

        # Size each column by what it holds, so a three-letter gene symbol is
        # not given the same width as a paragraph-long gene name.
        # A column can be populated yet still carry mostly blanks, which reads
        # as missing work row by row. Count what is really there so the chooser
        # and the note can both say so.
        populated = [sum(1 for r in disp_rows
                         if str(r.get(c) or "").strip() not in
                         ("", "NA", "na", "N/A", "None", "null", "-", "nan"))
                     for c in show]
        obs_colgroup = _colgroup([
            (max([len(label_of(c))] +
                 [len(str(r.get(c) or "")) for r in disp_rows] or [0]),
             max([len(w) for r in disp_rows
                  for w in str(r.get(c) or "").split()] or [0]),
             wrap_headers[i] or c in id_cols)
            for i, c in enumerate(show)])
        sparse = [(label_of(c), n)
                  for c, n in zip(show, populated)
                  if 0 < n < shown / 2]

        def _obs_cell(r, c, i):
            v = r.get(c)
            if c == "genome_id":
                # Display the unified Bin label everywhere; the raw id stays in
                # the title so the row and the download remain joinable.
                return _text_cell(mag_label(mag_labels, v), title=v)
            if c == "gene_name" and r.get("_undefined_gene_name"):
                # No name in the source; show that fact, with the raw token on
                # hover so the export and the cell agree.
                return ('<td class="wrap-cell" title="source value: undefined">'
                        '— no name in source</td>')
            if c == "gene_name" and "|" in str(r.get("_raw_gene_name") or ""):
                # Keep the source's composite key reachable without printing it
                # in the cell, so the display normalisation hides nothing.
                return (f'<td class="wrap-cell" title="{html.escape(str(r["_raw_gene_name"]))}">'
                        f'{html.escape(str(v))}</td>')
            if v not in (None, "") and wrap_headers[i]:
                return f'<td class="wrap-cell">{html.escape(str(v))}</td>'
            if c in id_cols:
                return _id_cell(v)
            if c in text_cols or c == "_tool_agreement":
                return _text_cell(v)
            return _num_cell(v)

        obs_rows_wrapped = "".join(
            "<tr>" + "".join(_obs_cell(r, c, i) for i, c in enumerate(show)) + "</tr>"
            for r in disp_rows)

        dropped_note = ""
        if dropped:
            names = ", ".join(label_of(d) for d in dropped)
            dropped_note = (
                f" Not shown: {names} — declared in the canonical schema but "
                f"empty for all {shown} rows of this run, so the column is "
                f"omitted rather than printed as dashes.")
        if sparse:
            pairs = ", ".join(f"{name} ({n} of {shown})" for name, n in sparse)
            dropped_note += (
                f" Partly populated, so most cells are blank by the source and "
                f"not by this report: {pairs}.")

        # Per-class enrichment panel. AMP calls rest on two predictors whose
        # scores disagree sharply here, so a bare count would be misleading:
        # a score distribution and the two-tool agreement column say how much
        # of the total is actually confident.
        kpi_extra = ""
        extra_html = ""
        tool_note = ""
        if key == "amp":
            def _score(v):
                try:
                    return float(v)
                except (TypeError, ValueError):
                    return None
            # Score both tools per row, then drop pairs. Filtering the two
            # lists independently and zipping them would pair a row's AMPir
            # score with a different row's AMPlyfy score wherever either
            # column has a gap.
            pairs = [(_score(r.get("prob_ampir")), _score(r.get("prob_amplify")))
                     for r in rows]
            pir = [a for a, b in pairs if a is not None]
            amp_l = [b for a, b in pairs if b is not None]
            if pir or amp_l:
                hi_pir = sum(1 for v in pir if v >= 0.5)
                hi_amp = sum(1 for v in amp_l if v >= 0.5)
                both = sum(1 for a, b in pairs
                           if a is not None and b is not None
                           and a >= 0.5 and b >= 0.5)
                kpi_extra = (
                    f'<div title="AMPir probability at or above 0.5."><b>{hi_pir}</b>'
                    f'<span>AMPir confident</span></div>'
                    f'<div title="AMPlyfy probability at or above 0.5."><b>{hi_amp}</b>'
                    f'<span>AMPlyfy confident</span></div>'
                    f'<div title="Both predictors at or above 0.5 — the two-tool agreement set.">'
                    f'<b>{both}</b><span>Both tools agree</span></div>')
                # Score-distribution table, one row per bucket, per tool.
                buckets = [("0.0 – 0.1", 0.0, 0.1), ("0.1 – 0.5", 0.1, 0.5),
                           ("0.5 – 0.9", 0.5, 0.9), ("0.9 – 1.0", 0.9, 1.0001)]
                def _bucket(vals, lo, hi):
                    return sum(1 for v in vals if lo <= v < hi)
                dist_rows = "".join(
                    "<tr>" + _text_cell(name)
                    + _num_cell(_bucket(pir, lo, hi))
                    + _num_cell(_bucket(amp_l, lo, hi)) + "</tr>"
                    for name, lo, hi in buckets)
                extra_html = f"""
  <h3 class="subhead">Predictor score distribution</h3>
  <p class="note">Where the two predictors actually place their confidence.
    A mass at the low end means most calls rest on one weak tool; the
    <b>Both tools agree</b> figure above is the subset where two independent
    predictors clear 0.5.</p>
  {_dl_buttons("ampdist", "amp_score_distribution")}
  {_tbl("ampdist", [("Score range", False), ("AMPir observations", True),
                    ("AMPlyfy observations", True)], dist_rows, max_h="sm")}
"""
            # AMP HMM scores are full-sequence E-values from a lenient
            # hmmsearch run: a value is the expected number of hits this good by
            # chance over the whole sequence database, so it is common and
            # legitimate for it to exceed 1. Under an ordinary significance
            # threshold (E <= 0.05) almost none of these calls would survive.
            # Saying so is not a caveat on the count; without it a reader
            # reasonably reads "E-value 14.1" as a reported bug.
            evals = [_score(r.get("evalue_hmmer")) for r in rows]
            evals = [v for v in evals if v is not None]
            sig = sum(1 for v in evals if v <= 0.05)
            if evals:
                tool_note = (
                    f" HMMER full-sequence E-value is the expected number of "
                    f"hits this strong by chance across the searched database, "
                    f"so values above 1 are valid: only {sig} of {len(evals)} "
                    f"AMP rows reach the conventional significance threshold "
                    f"(E \u2264 0.05). The remaining calls are retained under the "
                    f"run's lenient AMP reporting threshold, not because they are "
                    f"individually significant.")
            else:
                tool_note = ("Per-tool probabilities are the raw predictors "
                             "behind each call.")
        elif key == "arg":
            tool_note = ("ARG coverage has three facets — the percentage of the "
                         "gene matched, its depth, and the ratio between them.")
        else:
            # bgc_complete is a categorical antiSMASH call — Yes only when the
            # cluster lies on a contig edge-to-edge and is thus complete — not a
            # percentage. Printed bare, a run of "No" reads as a failed run
            # rather than as the expected outcome of fragmented assembly
            # contigs, so the note states what the value means.
            comp_vals = [(r.get("bgc_complete") or "").strip() for r in rows]
            yes = sum(1 for v in comp_vals if v.lower() == "yes")
            no = sum(1 for v in comp_vals if v.lower() == "no")
            tool_note = ("BGC probability is the antiSMASH call behind each "
                         "cluster; Completeness is antiSMASH's categorical "
                         "contig-edge call — a cluster reads Yes only when it "
                         "lies complete within a contig, so a No is expected "
                         "wherever a gene cluster straddles an assembly contig "
                         "boundary, not a cluster that failed to assemble.")
            if yes or no:
                tool_note += (f" This run: {yes} Yes / {no} No.")

        blocks.append(f"""
  <h3 class="subhead">{title} <span class="badge badge-annotation">{chip}</span></h3>
  <div class="kpi secondary">
    <div title="Source: {key}_table.tsv. Calculation: all rows."><b>{n_obs}</b><span>Observations</span></div>
    <div title="Calculation: genomes with at least one observation."><b>{n_genomes}</b><span>Genomes</span></div>
    {kpi_extra}
  </div>
  {_dl_buttons(f"{key}counts", f"{key}_per_genome")}
  {_tbl(f"{key}counts", count_headers, count_rows, max_h="sm")}
  {extra_html}
  {_dl_buttons(f"{key}body", f"{key}_table", _colpicker(f"{key}body", obs_headers, populated))}
  {_tbl(f"{key}body", obs_headers, obs_rows_wrapped, max_h="sm",
        table_cls="tbl-fixed", colgroup=obs_colgroup, sortable=True)}
  <p class="note" style="margin-top:6px">Observation table is scroll-capped but
    carries all {shown} rows per genome-sorted source; click a header to sort,
    and the downloads export the full table in the order shown.
    {tool_note}{gene_name_note}{dropped_note}</p>""")

    # ---------------------------------------------------------------- reconcile
    # AMP, ARG and BGC are cross-checked against each other at the resolution
    # each file supports. ARG and BGC rows carry coordinates, so their pairing
    # is a genuine interval overlap on the same contig; AMP rows carry only a
    # contig, so AMP co-location is a contig-level claim. Everything below is
    # counted from the three canonical tables, never inferred.
    def _num(v):
        try:
            return float(v)
        except (TypeError, ValueError):
            return None

    amp_rows = layer["tables"].get("amp", [])
    arg_rows = layer["tables"].get("arg", [])
    bgc_rows = layer["tables"].get("bgc", [])
    per_amp = layer.get("per_genome", {}).get("amp", {})
    per_arg = layer.get("per_genome", {}).get("arg", {})
    per_bgc = layer.get("per_genome", {}).get("bgc", {})

    def _coords(rows, resolve=False):
        out = []
        for r in rows:
            s, e = _num(r.get("start")), _num(r.get("end"))
            if s is not None and e is not None:
                c = resolve_contig(r, gene_to_contig) if resolve else r.get("contig_id")
                out.append((r.get("genome_id"), c, min(s, e), max(s, e)))
        return out

    # ARG rows name an ORF, so their contig is resolved before the interval
    # comparison; BGC rows already carry the contig.
    arg_coords = _coords(arg_rows, resolve=True)
    bgc_coords = _coords(bgc_rows)

    def ivl_overlap(a, b):
        return a[0] == b[0] and a[1] == b[1] and a[2] <= b[3] and b[2] <= a[3]

    arg_bgc_by_genome = {}
    for a in arg_coords:
        for b in bgc_coords:
            if ivl_overlap(a, b):
                arg_bgc_by_genome[a[0]] = arg_bgc_by_genome.get(a[0], 0) + 1
    arg_bgc_total = sum(arg_bgc_by_genome.values())

    # AMP and ARG rows name an ORF in contig_id, so both sides are resolved to
    # true contigs before the set membership test; otherwise an ORF id is
    # compared against a contig id and no AMP/ARG ever co-locates.
    arg_contigs = {(r.get("genome_id"), resolve_contig(r, gene_to_contig))
                   for r in arg_rows if r.get("contig_id")}
    bgc_contigs = {(r.get("genome_id"), r.get("contig_id")) for r in bgc_rows if r.get("contig_id")}
    amp_arg_by_genome, amp_bgc_by_genome = {}, {}
    for r in amp_rows:
        g, c = r.get("genome_id"), resolve_contig(r, gene_to_contig)
        if not c:
            continue
        amp_arg_by_genome[g] = amp_arg_by_genome.get(g, 0) + int((g, c) in arg_contigs)
        amp_bgc_by_genome[g] = amp_bgc_by_genome.get(g, 0) + int((g, c) in bgc_contigs)

    all_genomes = sorted(set(per_amp) | set(per_arg) | set(per_bgc))
    rec_body = "".join(
        "<tr>" + _text_cell(mag_label(mag_labels, g), title=g)
        + _num_cell(per_amp.get(g, 0))
        + _num_cell(per_arg.get(g, 0))
        + _num_cell(per_bgc.get(g, 0))
        + _num_cell(arg_bgc_by_genome.get(g, 0))
        + _num_cell(amp_arg_by_genome.get(g, 0))
        + _num_cell(amp_bgc_by_genome.get(g, 0))
        + "</tr>" for g in all_genomes)
    rec_body += ("<tr><td><b>Total</b></td>"
                 + _num_cell(sum(per_amp.values()))
                 + _num_cell(sum(per_arg.values()))
                 + _num_cell(sum(per_bgc.values()))
                 + _num_cell(arg_bgc_total)
                 + _num_cell(sum(amp_arg_by_genome.values()))
                 + _num_cell(sum(amp_bgc_by_genome.values()))
                 + "</tr>")
    has_coords = bool(arg_coords or bgc_coords)
    reconciliation_html = f"""
  <h3 class="subhead">Cross-layer reconciliation <span class="badge badge-derived">Derived metric</span></h3>
  <p class="note">Three separate annotation classes, now counted against each
    other per genome. <b>ARG × BGC</b> pairs are counted when their intervals
    overlap on the same contig of the same genome. <b>AMP co-location</b> is
    counted at contig level — an AMP observation on a contig that also carries
    an ARG or BGC annotation — because AMP rows carry no coordinates in the
    canonical schema. AMP and ARG rows name a predicted ORF, so their contig is
    resolved through <code>gene_table</code> (ORF → contig) before any
    comparison; a match therefore means the same contig, not a shared ORF id.
    All counts are per distinct observation.
    {"ARG and BGC rows carry coordinates in this run, so their pairing is interval-level, not homology-level." if has_coords else "No ARG or BGC row in this run carried coordinates, so the interval-overlap column is empty rather than guessed."}</p>
  <div class="panel-actions">
    <button class="dl primary" onclick="exportTable('fscanrec','archeaflow_'+G.run_id+'_funcscan_reconciliation.tsv')">Download TSV</button>
    <button class="dl primary" onclick="exportTableCSV('fscanrec','archeaflow_'+G.run_id+'_funcscan_reconciliation.csv')">Download CSV</button>
  </div>
  {_tbl("fscanrec",
        [("Genome", False),
         ("Antimicrobial peptide observations", True),
         ("Resistance gene observations", True),
         ("Biosynthetic cluster observations", True),
         ("Resistance × cluster interval overlaps", True),
         ("Peptide observations sharing a contig with a resistance gene", True),
         ("Peptide observations sharing a contig with a cluster", True)],
        rec_body, max_h="sm")}
"""
    return f"""
{_sec("funcscan", "acc-funcscan", "FUNCScan", "FUNCScan metabolic context",
      '<span class="badge badge-annotation">Annotation</span>')}
  {_qcard("These bins encode antimicrobial peptides, resistance genes or biosynthetic clusters, counted separately from the CAZyme layer.",
          "FUNCScan is a separate evidence path from the CAZyme layer: a feature found here is not a CAZyme observation. The three classes are reconciled against each other below — a genuine cross-layer overlap check at the resolution each file supports.",
          "Evidence: amp_table.tsv (Macrel, Neubi, AMPir, AMPlyfy, dRAMP), arg_table.tsv (CARD, DeepARG, fARGene, NCBI), bgc_table.tsv (antiSMASH).")}{reconciliation_html}{"".join(blocks)}
  <div class="source-strip">
    <span class="source-chip">Source: amp_table.tsv + arg_table.tsv + bgc_table.tsv</span>
    <span class="source-chip muted">fungus/microbe module output, canonical schema</span>
  </div>
</section>
"""


def build_substrate_section(layer: Optional[dict], mag_labels=None) -> str:
    if not layer:
        return ""
    mag_labels = mag_labels or {}
    rows = layer["rows"]
    substrates = layer["substrates"]
    body = "".join(
        "<tr>" + _text_cell(mag_label(mag_labels, r["genome_id"]),
                            title=r["genome_id"])
        + "".join(_num_cell(r.get(s)) for s in substrates)
        + "</tr>" for r in rows)
    n_genomes = len(rows)
    nonzero = {s for r in rows for s in substrates if int(r.get(s) or 0) > 0}
    detected = ", ".join(sorted(nonzero)) or "none"
    headers = [("Bin", False)] + [(s, True) for s in substrates]
    return f"""
{_sec("substrate", "acc-substrate", "CAZyme", "Substrate associations",
      '<span class="badge badge-annotation">Annotation</span>')}
  {_qcard("Each bin&apos;s CAZyme repertoire is cast onto the polysaccharides and glycans it is predicted to act on.",
          "A genome × substrate count table puts the CAZyme repertoire into function: the GH families above are only as informative as what they are annotated to cut. These are genic substrate casts from dbCAN-sub, not measured activity.",
          "Evidence: substrate_matrix.tsv (dbCAN-sub HMM search). A zero is an annotation result — no CAZyme predicted for that substrate — not a missing value.")}
  <div class="kpi secondary">
    <div title="Source: substrate_matrix.tsv. Calculation: distinct genome rows."><b>{n_genomes}</b><span>Genomes</span></div>
    <div title="Calculation: substrates with at least one non-zero count."><b>{len(nonzero)}/{len(substrates)}</b><span>Substrates detected</span></div>
  </div>
  <p class="note">Substrates with at least one count: <code>{html.escape(detected)}</code>.</p>
  {_dl_buttons("subsbody", "substrate_matrix")}
  {_tbl("subsbody", headers, body, max_h="none")}
  <div class="source-strip">
    <span class="source-chip">Source: substrate_matrix.tsv</span>
    <span class="source-chip muted">dbCAN-sub HMM search results</span>
  </div>
</section>
"""


def build_cgc_matrices_section(layer: Optional[dict], mag_labels=None) -> str:
    if not layer:
        return ""
    summary = layer.get("summary") or []
    annotation = layer.get("annotation") or []
    if not summary:
        return ""

    CGC_LABELS = {
        "n_cgcs": "Number of CAZyme gene clusters",
        "total_genes": "Total genes in clusters",
        "mean_genes_per_cgc": "Mean genes per cluster",
        "median_genes_per_cgc": "Median genes per cluster",
        "min_genes_per_cgc": "Minimum genes per cluster",
        "max_genes_per_cgc": "Maximum genes per cluster",
        "total_cazymes": "Total CAZymes",
        "total_tc": "Total transporters",
        "total_tf": "Total transcription factors",
        "total_stp": "Total signal transduction proteins",
        "total_sulfatase": "Total sulfatases",
        "total_peptidase": "Total peptidases",
        "total_unclassified": "Total unclassified genes",
        "mean_cgc_length_bp": "Mean cluster length (bp)",
        "median_cgc_length_bp": "Median cluster length (bp)",
        "min_cgc_length_bp": "Minimum cluster length (bp)",
        "max_cgc_length_bp": "Maximum cluster length (bp)",
        "total_cgc_length_bp": "Total cluster length (bp)",
    }
    cols = [c for c in summary[0] if c != "run_id"]
    headers = [("Bin", False) if c == "genome_id"
               else (CGC_LABELS.get(c, _humanize(c)), True) for c in cols]

    def _cgc_cell(r, c):
        if c == "genome_id":
            return _text_cell(mag_label(mag_labels, r.get(c)), title=r.get(c))
        return _num_cell(r.get(c))

    body = "".join(
        "<tr>" + "".join(_cgc_cell(r, c) for c in cols) + "</tr>"
        for r in summary)
    genomes_n = len(summary)
    ann_note = ""
    if annotation:
        # The annotation matrix is a wide genome-token count grid with no
        # readable presentation at 171 columns. It is catalogued — the file is
        # present, mapped and downloadable — but intentionally not drawn.
        ann_note = (f'<p class="note">The genome × annotation-token matrix '
                    f'({len(annotation)} genomes × '
                    f'{len(annotation[0]) - 1} tokens, '
                    f'<code>cgc_annotation_matrix.tsv</code>) is excluded from '
                    f'the inline report: at its full width it is a scroll-only '
                    f'wall of raw counts, and the same token palette is already '
                    f'presented per locus in the CGC Atlas below. The full '
                    f'matrix remains catalogued and downloadable from the '
                    f'Data catalog.</p>')
    return f"""
{_sec("cgcmatrices", "acc-cgc", "CGC", "CGC matrices",
      '<span class="badge badge-context">Genomic context</span>')}
  {_qcard("These CGC matrices summarise the aggregate structure and contents of the CAZyme gene clusters.",
          "The Atlas and neighbourhood panels draw the CGC layer gene by gene; this matrix summarises the same observations to genome level, so the aggregate structure of the CAZyme gene clusters is directly inspectable.",
          "Evidence: cgc_summary_matrix.tsv, derived from cgc_gene_table (dbCAN-CGC annotation). The annotation-token matrix is catalogued but not drawn — see the Data catalog.")}
  <h3 class="subhead">CGC summary matrix</h3>
  {ann_note}
  {_dl_buttons("cgcsum", "cgc_summary_matrix")}
  {_tbl("cgcsum", headers, body, max_h="sm")}
  <div class="source-strip">
    <span class="source-chip">Source: cgc_summary_matrix.tsv (derived from cgc_gene_table)</span>
    <span class="source-chip muted">{genomes_n} genomes · cgc_annotation_matrix.tsv downloadable from the Data catalog</span>
  </div>
</section>
"""


def load_comparative_summary(canonical: Path) -> dict:
    path = canonical / "comparative_summary.json"
    if not path.is_file():
        return {}
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return {}


def build_comparative_scope_note(summary: dict, mag_rows) -> str:
    """State honestly what the comparative layer covers, and what it omits.

    mash_table/fastani_table/comparative_summary are keyed on the SAMPLING unit
    (the community assembly), so an all-pairs comparison across the recovered
    MAGs is not what they contain. Quoting their genome count beside the report's
    MAG count invites the reading that the genomes were compared. They were not.
    """
    if not summary:
        return ""
    n_genomes = summary.get("n_genomes")
    n_pairs = summary.get("expected_pairs")
    n_mags = len(mag_rows or [])
    parts = []
    if n_genomes is not None:
        parts.append(f"{n_genomes} genomic unit(s)")
    if n_pairs is not None:
        parts.append(f"{n_pairs} expected pair(s)")
    covered = " and ".join(parts) if parts else "an unspecified set"
    mag_note = ""
    if n_mags:
        all_pairs = n_mags * (n_mags - 1) // 2
        mag_note = (f" An all-pairs comparison across the {n_mags} recovered "
                    f"MAGs would be {all_pairs} pairs; that comparison was not "
                    f"run, and no genome-to-genome distance for the MAGs is "
                    f"claimed here.")
    return (
        '<div class="tierbox" style="margin-top:10px">'
        '<b>Comparative scope.</b> The Mash and FastANI tables describe '
        f'{covered} — the sampling unit, keyed on the community assembly, not on '
        'the recovered bins. They are catalogued and downloadable, but their '
        'distances do not apply to the MAGs in the inventory above.' + mag_note
        + '</div>')


def _identity_label(entry: dict) -> str:
    """Row-resolution level of a catalog file, stated so a reader can map a
    table to the scale it describes (genome, gene, cluster, run)."""
    f = entry["file"]
    if f in ("genome_table.tsv", "qc_table.tsv", "mag_table.tsv",
             "ssu_heterogeneity_table.tsv", "genome_ids.tsv",
             "proteome_table.tsv", "proteome_pi_profile.tsv"):
        return "genome"
    if f in ("mash_table.tsv", "fastani_table.tsv"):
        return "genome pair"
    if f in ("cazyme_table.tsv", "sulfatase_table.tsv", "cgc_gene_table.tsv",
             "amp_table.tsv", "arg_table.tsv", "bgc_table.tsv",
             "protein_table.tsv", "gene_table.tsv"):
        return "gene"
    if "cgc_" in f:
        return "gene / cluster"
    if "sulfatase" in f or "cazyme" in f:
        return "genome × family"
    if f in ("substrate_matrix.tsv",):
        return "genome × substrate"
    if f == "taxonomic_profile_table.tsv":
        return "genome × tool × taxon"
    if f == "taxonomic_profile_status.tsv":
        return "genome × tool"
    if f in ("provenance.yml", "validation_passed.txt", "comparative_summary.json"):
        return "run"
    return "—"


def build_catalog_section(catalog_rows, unmapped) -> str:
    rows = []
    for r in catalog_rows:
        present = "present" if r["present"] else ("−" if r["file"] == "taxonomy_table.tsv" else "absent")
        style = ""
        if present == "present":
            style = ' class="badge badge-annotation"'
        elif r["file"] == "taxonomy_table.tsv":
            style = ' class="badge badge-derived"'
        rows.append(
            "<tr>" + _text_cell(r["file"])
            + _text_cell(present)
            + _num_cell(r["rows"])
            + "<td>" + html.escape(r["source"] or "") + "</td>"
            + _text_cell(r["section"])
            + "<td class='wrapnote'>" + html.escape(r["note"] or "") + "</td>"
            + "<td>" + _identity_label(r) + "</td>"
            + "<td class='mono'>" + html.escape(r["file"]) + "</td>"
            + "</tr>")
    body = "".join(rows)
    present_count = sum(1 for r in catalog_rows if r["present"])
    total = len(catalog_rows)
    orphan = f"<div class='kpi primary' style='margin-top:.8rem'><div title='A produced table with no section above.'><b style='color:#c51b7d'>{len(unmapped)}</b><span>orphan tables</span></div></div>" if unmapped else \
        '<p class="note" style="margin-top:.6rem">Every produced canonical file is mapped to a section — zero orphan tables.</p>'
    return f"""
{_sec("catalog", "acc-catalog", "Data catalog", "Data catalog",
      '<span class="badge badge-derived">Manifest</span>')}
  {_qcard("Every file this run produced is mapped to the section that reads it, with none orphaned.",
          "A produced table that no section reads is a silent discrepancy: it either records data nobody trusts or mentions data nobody looks at. The catalog maps every canonical file to where it is used, and confirms none are orphaned.",
          "Evidence: the REPORT_CATALOG manifest, verified thumb-in-thumb against the canonical directory. Absence of an optional stage is recorded as <code>absent</code>, and <code>taxonomy_table.tsv</code> is listed as deferred (GTDB-Tk) rather than silently omitted.")}
  <div class="kpi secondary">
    <div title="Calculation: catalog entries whose file is present in the canonical directory."><b>{present_count}/{total}</b><span>Canonical files present</span></div>
    <div title="Calculation: distinct report sections the catalog feeds."><b>{len({r["section"] for r in catalog_rows})}</b><span>Sections mapped</span></div>
  </div>
  {_dl_buttons("catbody", "data_catalog")}
  {_tbl("catbody", [("File", False), ("Present", False), ("Rows", True),
                    ("Source", False), ("Report section", False),
                    ("Biological meaning", False), ("Identity level", False),
                    ("Downloadable file", False)], body, max_h="none")}
  {orphan}
  <div class="source-strip">
    <span class="source-chip">Manifest: REPORT_CATALOG in build_cazyme_report.py</span>
    <span class="source-chip muted">verified against the canonical directory</span>
  </div>
</section>
"""


# =============================================================================
# FRONTEND: CSS, HTML, JS – redesigned with unified ocean theme, dark/light mode
# =============================================================================

CSS = """
/* =====================================================================
   ArcheaFlow report — professional design system 0.4.0
   ---------------------------------------------------------------------
   Layout: MultiQC-style — sticky left sidebar (grouped, scroll-aware)
   + central content column. Dark "chrome" zones (header, sidebar,
   evidence boxes, footer) over a light reading surface.
   Section identity is carried by a per-domain accent colour; the same
   accent is used for the section heading, its sidebar entry when
   active, and the chips inside that section.
   Accessibility: WCAG-AA text contrast, focus rings, no colour-only
   signalling (counts and text always beside colour), no hover-only
   tooltip dependence.
   ===================================================================== */

:root {
  /* -- chrome (dark zones) */
  --navy-900: #0c2030;
  --navy-800: #123049;
  --navy-700: #1a3f5c;
  --navy-ink: #0a1a27;
  --chrome-text: #e8f1f8;
  --chrome-muted: #9fb6ca;
  --chrome-line: #24465f;

  /* -- reading surface (light) */
  --bg: #eef2f6;
  --surface: #ffffff;
  --surface-2: #f7fafc;
  --ink: #17232e;
  --ink-soft: #3f4f5e;
  --muted: #60707f;
  --faint: #8b9aa7;
  --line: #d6e0e8;
  --line-strong: #9fb3c4;
  --shadow: 0 1px 2px rgba(12, 32, 48, 0.08), 0 4px 14px rgba(12, 32, 48, 0.05);
  --shadow-lg: 0 8px 30px rgba(12, 32, 48, 0.16);
  --radius: 8px;
  --radius-sm: 5px;

  /* -- domain accents (semantic, documented) */
  --acc-overview:  #334e68;
  --acc-dataset:   #0e7490;
  --acc-genomes:   #0e7490;
  --acc-proteome:  #0f766e;
  --acc-mag:       #3a7d44;
  --acc-cazyme:    #2c7fb8;
  --acc-sulfatase: #c51b7d;
  --acc-cgc:       #6d4c9f;
  --acc-substrate: #7a8a2b;
  --acc-funcscan:  #3f7a3f;
  --acc-comparative: #475569;
  --acc-catalog:   #334e68;
  --acc-provenance: #334e68;

  --mono: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  --sans: system-ui, -apple-system, "Segoe UI", Roboto, "Helvetica Neue", "Noto Sans", Arial, sans-serif;

  /* -- semantic state tokens (overridden by [data-theme=dark]) */
  --head-ink: var(--navy-800);
  --row-hover: #e8f2f9;
  --sel-bg: #dcebfa;
  --hatch-a: #eef2f5;
  --hatch-b: #e2e9ee;
  --dl-hover: #e8f2f9;
  --code-bg: rgba(12,32,48,.07);
  --badge-annotation-bg: #e8f1f8;  --badge-annotation-bd: #c5ddec;
  --badge-context-bg: #ece8f6;     --badge-context-bd: #d4cbeb;
  --badge-derived-bg: #e5f1ef;     --badge-derived-bd: #c4e0da;
  --badge-prediction-bg: #eef2e8;  --badge-prediction-bd: #d5e0c8;
  --badge-genome-bg: #e2f0f4;      --badge-genome-bd: #c2e0ea;
}

* { box-sizing: border-box; }

html { scroll-behavior: smooth; }

body {
  margin: 0;
  background: var(--bg);
  color: var(--ink);
  font-family: var(--sans);
  font-size: 0.85rem;
  line-height: 1.55;
}

/* ------------------------------------------------------------ topbar */
.topbar {
  background: linear-gradient(180deg, var(--navy-800), var(--navy-900));
  color: var(--chrome-text);
  border-bottom: 3px solid var(--acc-cazyme);
  padding: 0;
}
.topbar-inner {
  max-width: 1520px;
  margin: 0 auto;
  padding: 1.15rem 1.6rem 1.05rem;
}
.topbar .brand-row {
  display: flex;
  align-items: baseline;
  gap: .6rem;
  flex-wrap: wrap;
}
.brand {
  font-size: .62rem;
  font-weight: 800;
  letter-spacing: 3px;
  text-transform: uppercase;
  color: var(--chrome-muted);
}
.brand b { color: var(--chrome-text); }
.topbar h1 {
  margin: .2rem 0 0;
  font-size: 1.42rem;
  font-weight: 700;
  letter-spacing: -0.3px;
  color: #ffffff;
  line-height: 1.2;
}
.topbar h1 em { font-style: normal; color: #7cc4f0; font-weight: 600; }
.topbar .sub {
  color: var(--chrome-muted);
  margin-top: .4rem;
  font-size: .78rem;
  line-height: 1.5;
}
.topbar .sub code { background: rgba(255,255,255,.12); color: #cfe7f7; }
.theme-toggle {
  display: inline-flex;
  align-items: center;
  gap: .45rem;
  margin-top: .65rem;
  padding: .32rem .7rem;
  font-size: .7rem;
  font-weight: 650;
  color: var(--chrome-text);
  background: rgba(255,255,255,.08);
  border: 1px solid var(--chrome-line);
  border-radius: 999px;
  cursor: pointer;
  transition: background .12s ease;
}
.theme-toggle:hover { background: rgba(255,255,255,.16); }
.theme-toggle .tt-icon { font-size: .82rem; line-height: 1; }

/* ------------------------------------------------------------ layout */
.layout {
  display: grid;
  grid-template-columns: 258px minmax(0, 1fr);
  max-width: 1520px;
  margin: 0 auto;
}
.sidebar {
  position: sticky;
  top: 0;
  align-self: start;
  height: 100vh;
  overflow-y: auto;
  background: var(--navy-900);
  color: var(--chrome-muted);
  padding: .9rem .55rem 2rem;
  border-right: 1px solid var(--chrome-line);
}
.sidebar .side-brand {
  padding: .15rem .7rem .6rem;
  font-size: .6rem;
  font-weight: 800;
  letter-spacing: 2.5px;
  text-transform: uppercase;
  color: var(--chrome-muted);
}
.nav-group { margin: .1rem 0 .55rem; }
.nav-group summary {
  cursor: pointer;
  list-style: none;
  padding: .34rem .6rem;
  font-size: .66rem;
  font-weight: 700;
  letter-spacing: 1px;
  text-transform: uppercase;
  color: var(--chrome-muted);
  border-radius: var(--radius-sm);
  user-select: none;
  display: flex;
  align-items: center;
  gap: .45rem;
}
.nav-group summary::-webkit-details-marker { display: none; }
.nav-group summary::before {
  content: "▸";
  font-size: .6rem;
  transition: transform .12s ease;
  color: var(--faint);
}
.nav-group[open] summary::before { transform: rotate(90deg); }
.nav-group summary:hover { background: rgba(255,255,255,.05); color: var(--chrome-text); }
.nav-group .nav-links { display: flex; flex-direction: column; }
.nav-link {
  display: block;
  padding: .34rem .7rem .34rem 1.15rem;
  margin: .08rem .2rem;
  font-size: .76rem;
  color: var(--chrome-muted);
  text-decoration: none;
  border-left: 3px solid transparent;
  border-radius: 0 var(--radius-sm) var(--radius-sm) 0;
  transition: background .1s, color .1s, border-color .1s;
}
.nav-link:hover { background: rgba(255,255,255,.05); color: var(--chrome-text); }
.nav-link:focus-visible { outline: 2px solid #7cc4f0; outline-offset: -2px; border-radius: var(--radius-sm); }
.nav-link.active {
  background: rgba(124,196,240,.10);
  color: #ffffff;
  border-left-color: #7cc4f0;
}
.nav-link[data-acc] { border-left-color: var(--acc); }
.nav-link.active[data-acc] { background: color-mix(in srgb, var(--acc) 22%, transparent); border-left-color: var(--acc); color: #ffffff; }

.content { min-width: 0; padding: 1.05rem 1.6rem 3rem; }

main.content section {
  scroll-margin-top: .8rem;
}
main.content > section {
  background: var(--surface);
  border: 1px solid var(--line);
  border-radius: var(--radius);
  box-shadow: var(--shadow);
  padding: 1rem 1.15rem 1.1rem;
  margin-bottom: 1.15rem;
}

/* ------------------------------------------------------------ section headers + question */
.sec-head { display: flex; align-items: flex-start; gap: .7rem; }
.sec-head .sec-rule {
  width: 5px;
  align-self: stretch;
  min-height: 26px;
  border-radius: 3px;
  background: var(--acc, var(--acc-overview));
}
h2 {
  margin: 0;
  font-size: 1.05rem;
  font-weight: 700;
  letter-spacing: -0.2px;
  color: var(--head-ink);
  line-height: 1.3;
}
.sec-kicker {
  font-size: .62rem;
  font-weight: 700;
  letter-spacing: 1.4px;
  text-transform: uppercase;
  color: var(--acc, var(--acc-overview));
  margin: 0 0 .15rem;
}
/* A centred interpretation panel: the section's key reading, its rationale and
   its exact evidence, stacked and horizontally centred. A top accent rule
   replaces the old left border so the panel is symmetric. */
.qcard {
  border: 1px solid var(--line);
  border-top: 4px solid var(--acc, var(--acc-overview));
  background: var(--surface-2);
  border-radius: var(--radius-sm);
  padding: .7rem 1.1rem;
  margin: .7rem auto .9rem;
  max-width: 68ch;
  text-align: center;
}
.qcard .q-label {
  font-size: .62rem;
  font-weight: 800;
  letter-spacing: 1.2px;
  text-transform: uppercase;
  color: var(--acc, var(--acc-overview));
}
.qcard .q-text { font-size: .9rem; color: var(--ink); margin: .25rem auto .4rem; font-weight: 650; }
.qcard .q-why { font-size: .76rem; color: var(--ink-soft); margin: .15rem auto; }
.qcard .q-evidence { font-size: .68rem; color: var(--muted); margin-top: .35rem; }
.qcard code { font-family: var(--mono); font-size: .68rem; background: var(--code-bg); padding: 0 3px; border-radius: 3px; }

h3.subhead {
  font-size: .86rem;
  font-weight: 700;
  color: var(--head-ink);
  margin: 1.1rem 0 .35rem;
  border-left: 3px solid var(--acc, var(--acc-overview));
  padding-left: .55rem;
}

.badge {
  font-size: .6rem;
  font-weight: 800;
  letter-spacing: .8px;
  padding: 2px 7px;
  border-radius: 999px;
  text-transform: uppercase;
  white-space: nowrap;
  vertical-align: middle;
}
.badge-annotation { background: var(--badge-annotation-bg); color: var(--acc-cazyme); border: 1px solid var(--badge-annotation-bd); }
.badge-context    { background: var(--badge-context-bg); color: var(--acc-cgc); border: 1px solid var(--badge-context-bd); }
.badge-derived    { background: var(--badge-derived-bg); color: var(--acc-proteome); border: 1px solid var(--badge-derived-bd); }
.badge-prediction { background: var(--badge-prediction-bg); color: var(--acc-mag); border: 1px solid var(--badge-prediction-bd); }
.badge-genome     { background: var(--badge-genome-bg); color: var(--acc-dataset); border: 1px solid var(--badge-genome-bd); }

p.note {
  color: var(--ink-soft);
  font-size: .77rem;
  margin: .45rem 0 .7rem;
  max-width: none;
}
p.note b { color: var(--ink); }

/* ------------------------------------------------------------ tables (unified) */
.tbl-wrap {
  border: 1px solid var(--line);
  border-radius: var(--radius);
  overflow: auto;
  width: 100%;
  margin: .3rem 0 .8rem;
}
/* A table whose columns are set by <colgroup> under table-layout:fixed cannot
   exceed its wrapper, so a horizontal scrollbar there is a Chrome scrollWidth
   accounting artifact rather than real overflow. Clipping it keeps the table
   edge-to-edge; the vertical cap is unaffected. */
.tbl-wrap.tbl-sized { overflow-x: hidden; }
.tbl-wrap.max-h-sm { max-height: 320px; }
.tbl-wrap.max-h-lg { max-height: 560px; }
.tbl-wrap.max-h-none { max-height: none; }
table.tbl {
  border-collapse: collapse;
  width: 100%;
  font-variant-numeric: tabular-nums;
  font-size: .78rem;
}
table.tbl thead th {
  position: sticky;
  top: 0;
  z-index: 2;
  background: var(--navy-800);
  color: var(--chrome-text);
  font-weight: 650;
  font-size: .72rem;
  letter-spacing: .2px;
  /* Headers are centred over their column; cells keep their own alignment
     (text left, numbers right) so a long identifier stays scannable. */
  text-align: center;
  vertical-align: middle;
  padding: .52rem .7rem;
  /* A header that cannot wrap overrides the <colgroup> and forces the whole
     table into a horizontal scroll, so headers break like their columns do. */
  white-space: normal;
  overflow-wrap: break-word;
  word-break: normal;
  line-height: 1.35;
  border-bottom: 2px solid var(--chrome-line);
}
table.tbl thead th[data-k] { cursor: pointer; }
table.tbl thead th[data-k]:hover { color: #ffffff; text-decoration: underline; }
/* The numeric header keeps its right alignment with its values, overriding the
   centred default so the label sits over the digits it describes. */
table.tbl thead th.num { text-align: right; }
table.tbl tbody td {
  padding: .45rem .7rem;
  border-bottom: 1px solid var(--line);
  /* Vertical centring keeps a one-line cell level with a wrapped neighbour;
     overflow-wrap lets any value break rather than overflow its column. */
  vertical-align: middle;
  text-align: left;
  overflow-wrap: anywhere;
  word-break: normal;
}
table.tbl.tbl-fixed tbody td {
  /* Belt and braces against a cell escaping its column. A <colgroup> width is
     computed from character counts, which cannot see the cell's horizontal
     padding, so the widest value in a narrow column can still overhang by a
     few pixels and hand the whole table a scrollbar. Letting any cell break
     its own text is a last resort that costs nothing: a column already wide
     enough never reaches it, and one that is not becomes readable instead of
     clipped. */
  overflow-wrap: anywhere;
}
table.tbl tbody tr:nth-child(even) { background: var(--surface-2); }
table.tbl tbody tr:hover { background: var(--row-hover); }
table.tbl tbody tr.selected { background: var(--sel-bg); box-shadow: inset 3px 0 0 var(--acc-cazyme); }
table.tbl td.num { text-align: right; white-space: nowrap; }
table.tbl td.mono, table.tbl td.mono code { font-family: var(--mono); font-size: .72rem; }
/* Identifier cells wrap rather than clip: nothing is hidden behind an ellipsis
   or a horizontal scroll. The wrapper's overflow is the last resort. */
table.tbl td.mono { overflow-wrap: anywhere; }
table.tbl td.code-cell { font-family: var(--mono); font-size: .72rem; overflow-wrap: anywhere; line-height: 1.4; }
/* Under table-layout:fixed a column can be squeezed narrower than its content
   and start clipping mid-token. A per-column <colgroup> now sets each width
   from the content itself, so this only needs to say how the cell breaks. */
table.tbl.tbl-fixed td.code-cell {
  max-width: none;
  white-space: normal;
  overflow-wrap: anywhere;
  line-height: 1.4;
}
table.tbl .zero { color: var(--faint); }
/* Click-to-sort on the server-built observation tables. The cue only appears on
   the column actually being sorted, so an unsorted table costs no width and
   the reader still learns the headers are live from the pointer + tooltip. */
table.tbl.tbl-sortable thead th[data-sort] { cursor: pointer; user-select: none; }
table.tbl.tbl-sortable thead th[data-sort]:hover { background: var(--navy-700); color: #fff; }
table.tbl .sortcue {
  display: inline-block; width: .7em; margin-left: .3em; opacity: 0;
  font-size: .9em; color: #7cc4f0;
}
table.tbl thead th[data-sort]:hover .sortcue { opacity: .45; }
table.tbl thead th.sort-asc .sortcue { opacity: 1; }
table.tbl thead th.sort-desc .sortcue { opacity: 1; }
table.tbl thead th.sort-asc .sortcue::after { content: "\2191"; }
table.tbl thead th.sort-desc .sortcue::after { content: "\2193"; }
table.tbl tfoot td { padding: .45rem .7rem; font-size: .72rem; color: var(--muted); }
table.tbl.tbl-fixed { table-layout: fixed; }
table.tbl.tbl-fixed thead th { white-space: normal; line-height: 1.35; }
/* Long free-text fields wrap inside their column instead of forcing the whole
   table wider. The cell shows its full text rather than clipping it; the
   download carries the same value. */
table.tbl td.wrap-cell {
  white-space: normal;
  overflow-wrap: anywhere;
  line-height: 1.4;
  font-size: .68rem;
}

/* ------------------------------------------------------------ generic figure/matrix tables */
.heat-surface { background: var(--surface); }
.heat { border-collapse: separate; border-spacing: 0; font-size: .68rem; font-variant-numeric: tabular-nums; }
.heat th { background: none; border: none; box-shadow: none; padding: 2px 4px; font-weight: 650; color: var(--ink-soft); cursor: default; }
.heat tbody th { text-align: right; color: var(--ink-soft); font-weight: 600; white-space: nowrap; padding-right: .55rem; position: sticky; left: 0; background: var(--surface); z-index: 2; }
.heat tbody th.row-lab { background: var(--surface); }
.heat .hcorner { position: sticky; left: 0; background: var(--surface); z-index: 3; }
.heat .hgap { width: 9px; background: none; border: 0; padding: 0; }
.heat .rot { height: 84px; vertical-align: bottom; padding: 0 0 3px; }
.heat .rot span { writing-mode: vertical-rl; transform: rotate(180deg); font-size: .6rem; color: var(--muted); white-space: nowrap; }
.hc { width: 27px; height: 23px; border: 1px solid var(--surface); text-align: center; color: var(--ink); font-size: .58rem; font-variant-numeric: tabular-nums; background: var(--line); cursor: default; }
.hc.hz { background: repeating-linear-gradient(45deg, var(--hatch-a), var(--hatch-a) 3px, var(--hatch-b) 3px, var(--hatch-b) 6px); }
.hc:hover { outline: 2px solid var(--acc-cazyme); outline-offset: -2px; position: relative; z-index: 1; }

/* ------------------------------------------------------------ controls, panels */
.panel-actions { display: flex; gap: .4rem; justify-content: flex-end; flex-wrap: wrap; margin-bottom: .35rem; }
button {
  font: inherit;
  font-size: .72rem;
  padding: .32rem .7rem;
  border: 1px solid var(--line-strong);
  border-radius: var(--radius-sm);
  background: var(--surface);
  color: var(--ink);
  cursor: pointer;
  transition: border-color .1s, background .1s, color .1s;
}
button:hover { border-color: var(--acc-cazyme); color: var(--acc-cazyme); }
button:focus-visible { outline: 2px solid var(--acc-cazyme); outline-offset: 1px; }
button.dl { background: var(--surface); }
button.dl:hover { background: var(--dl-hover); }
button.dl.primary { background: var(--navy-800); color: var(--chrome-text); border-color: var(--navy-800); }
button.dl.primary:hover { background: var(--navy-700); color: #ffffff; }

.controls { display: flex; gap: .9rem; align-items: center; margin-bottom: .7rem; flex-wrap: wrap; font-size: .78rem; }
.controls label.opt { display: inline-flex; align-items: center; gap: .3rem; margin-right: .55rem; color: var(--ink-soft); cursor: pointer; }
input[type="search"], select {
  font: inherit; font-size: .78rem;
  padding: .3rem .55rem;
  border: 1px solid var(--line-strong); border-radius: var(--radius-sm);
  background: var(--surface); color: var(--ink);
}
select:focus, input:focus { outline: 2px solid var(--acc-cazyme); outline-offset: 1px; }
input[type="range"] { accent-color: var(--acc-cazyme); }

/* ------------------------------------------------------------ KPI tiles */
.kpi { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: .7rem; margin: .3rem 0 .7rem; }
.kpi div {
  border: 1px solid var(--line);
  border-radius: var(--radius);
  padding: .65rem .8rem;
  background: var(--surface-2);
}
.kpi b {
  display: block; font-size: 1.35rem; font-weight: 750;
  letter-spacing: -0.5px; color: var(--navy-800);
  font-variant-numeric: tabular-nums; line-height: 1.1;
}
.kpi span { color: var(--muted); font-size: .7rem; }
.kpi .kpi-help { display: block; margin-top: .12rem; color: var(--faint); font-size: .66rem; }
.kpi.secondary div { background: var(--surface); }

.kpi-strip-label { font-size: .6rem; text-transform: uppercase; letter-spacing: 1.1px; color: var(--muted); font-weight: 800; margin: .3rem 0 .4rem; }

/* ------------------------------------------------------------ source chips */
.source-strip { display: flex; gap: .45rem; flex-wrap: wrap; margin: .4rem 0 .5rem; }
.source-chip {
  display: inline-flex; align-items: center;
  padding: .2rem .55rem;
  border: 1px solid var(--line); border-radius: 999px;
  background: var(--surface-2); color: var(--muted);
  font-size: .66rem; font-weight: 650;
}
.source-chip.muted { background: transparent; color: var(--faint); font-weight: 500; }

/* ------------------------------------------------------------ evidence boxes (dark) */
.tierbox, .method {
  border: 1px solid var(--chrome-line);
  border-left: 5px solid var(--acc-cazyme, var(--acc-overview));
  background: linear-gradient(180deg, var(--navy-800), var(--navy-900));
  color: var(--chrome-text);
  border-radius: var(--radius);
  padding: .8rem 1rem;
  font-size: .78rem;
  margin-bottom: .75rem;
  box-shadow: var(--shadow);
}
.tierbox b { color: #ffffff; }
.tierbox p { margin: .4rem 0 0; }
.tierbox code, .method code { color: #bfe0f5; background: rgba(255,255,255,.10); }
.tierbox a, .method a { color: #7cc4f0; }
.method { display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap: .6rem 1.3rem; }
.method div { color: var(--chrome-text); }
.method b { color: #ffffff; }

/* ------------------------------------------------------------ class composition */
.class-summary { display: grid; grid-template-columns: repeat(6, minmax(0, 1fr)); gap: .4rem; margin: .4rem 0 .8rem; }
.class-chip { border: 1px solid var(--line); border-radius: var(--radius-sm); padding: .4rem .5rem; background: var(--surface-2); }
.class-chip b { display: block; font-size: .78rem; color: var(--ink); }
.class-chip span { color: var(--muted); font-size: .64rem; }

.genomerow { display: grid; grid-template-columns: 92px 1fr 58px; gap: .7rem; align-items: center; margin-bottom: .55rem; }
.barlab { font-size: .72rem; color: var(--muted); text-align: right; font-family: var(--mono); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.bartrack { height: 20px; display: flex; background: var(--line); border-radius: var(--radius-sm); overflow: hidden; }
.seg { height: 100%; transition: width .3s ease; cursor: default; }
.barval { font-size: .74rem; color: var(--ink-soft); font-variant-numeric: tabular-nums; text-align: right; }
.ccells { grid-column: 2; display: grid; grid-template-columns: repeat(6, minmax(0,1fr)); gap: .35rem; margin-top: .25rem; }
.ccell { font-size: .7rem; color: var(--ink); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; border-left: 1px solid var(--line); padding-left: .4rem; }

/* ------------------------------------------------------------ tier effect block */
.tierbar-cell { width: 15%; }
.tierbar {
  display: flex;
  align-items: center;
  height: 14px;
  border-radius: 2px;
  background: var(--line);
  overflow: hidden;
}
.tierbar-base { height: 100%; background: var(--acc-cazyme); }
.tierbar-add { height: 100%; background: var(--acc-cazyme); opacity: .3; }
.cls-swatch {
  display: inline-block;
  width: 8px;
  height: 8px;
  border-radius: 2px;
  margin-right: 6px;
  background: #2c7fb8;
}
.cls-swatch.tbl-gh { background: #2c7fb8; }
.cls-swatch.tbl-gt { background: #7fbc41; }
.cls-swatch.tbl-ce { background: #d95f0e; }
.cls-swatch.tbl-pl { background: #8073ac; }
.cls-swatch.tbl-aa { background: #c51b7d; }
.cls-swatch.tbl-cbm { background: #01665a; }

/* ------------------------------------------------------------ family distribution panels */
.ccell:first-child { border-left: 0; padding-left: 0; }
.ccell b { font-weight: 650; }
.ccell i.dot { width: 7px; height: 7px; border-radius: 50%; display: inline-block; margin-right: 4px; }
.ccell.z { color: var(--faint); }
.ccell.z i.dot { opacity: .32; }
.ccell i { font-style: normal; color: var(--muted); }

.ctl-head { font-size: .62rem; text-transform: uppercase; letter-spacing: 1px; color: var(--muted); font-weight: 800; margin-bottom: .3rem; }
.ctl-note { font-size: .7rem; color: var(--muted); margin-top: .35rem; max-width: 340px; line-height: 1.5; }

/* ------------------------------------------------- companion report index */
/* Links out to the other reports this run produced. Deliberately a distinct
   treatment from .method: these leave the document, so they are marked as
   such rather than reading as another paragraph of prose. */
.companions {
  margin: 1.1rem 0 1.3rem;
  border: 1px solid var(--line-strong);
  border-left: 3px solid var(--acc-overview);
  border-radius: var(--radius);
  background: var(--surface-2);
  padding: .8rem 1rem .9rem;
}
.companions-lead { font-size: .76rem; color: var(--ink-soft); margin: 0 0 .5rem; }
.companion-list { list-style: none; margin: 0; padding: 0; display: grid; gap: .4rem; }
.companion-list li {
  display: flex; flex-wrap: wrap; align-items: baseline; gap: .5rem;
  font-size: .72rem;
}
.companion-list a {
  color: var(--accent); font-weight: 600; text-decoration: none;
  border-bottom: 1px solid color-mix(in srgb, var(--accent) 45%, transparent);
}
.companion-list a:hover { border-bottom-color: var(--accent); }
.companion-list a::after { content: "\2197"; font-size: .8em; margin-left: .25em; opacity: .7; }
.companion-list span { color: var(--muted); }

/* ------------------------------------------------- column chooser (MultiQC-style) */
.colpick { position: relative; display: inline-block; }
.colpick > summary {
  list-style: none;
  display: inline-flex;
  align-items: center;
  gap: .3rem;
  border: 1px solid var(--line-strong);
  background: var(--surface-2);
  color: var(--ink-soft);
  border-radius: var(--radius-sm);
  padding: .3rem .55rem;
  font-size: .7rem;
  cursor: pointer;
  user-select: none;
}
.colpick > summary::-webkit-details-marker { display: none; }
.colpick > summary:hover { border-color: var(--acc-cazyme); color: var(--ink); }
.colpick[open] > summary { border-color: var(--acc-cazyme); color: var(--ink); }
.colpick-menu {
  position: absolute;
  z-index: 40;
  top: calc(100% + 4px);
  left: 0;
  min-width: 15rem;
  max-height: 20rem;
  overflow: auto;
  background: var(--surface);
  border: 1px solid var(--line-strong);
  border-radius: var(--radius);
  box-shadow: 0 8px 24px rgba(0,0,0,.28);
  padding: .3rem;
}
.colpick-menu label {
  display: flex;
  align-items: center;
  gap: .4rem;
  padding: .22rem .3rem;
  border-radius: var(--radius-sm);
  font-size: .7rem;
  color: var(--ink-soft);
  cursor: pointer;
}
.colpick-menu label:hover { background: var(--surface-2); color: var(--ink); }
.colpick-menu input { accent-color: var(--acc-cazyme); margin: 0; }
.colpick-menu .cp-hint {
  font-size: .62rem; color: var(--muted); padding: .2rem .3rem .35rem;
  border-bottom: 1px solid var(--line); margin-bottom: .25rem;
}
.colpick-menu .cp-count { margin-left: auto; color: var(--muted); font-variant-numeric: tabular-nums; }
table.tbl th.col-off, table.tbl td.col-off { display: none; }

.caxis { display: grid; grid-template-columns: 92px 1fr 58px; gap: .7rem; align-items: center; margin-top: .1rem; }
.axistrack { position: relative; height: 17px; border-top: 1px solid var(--line-strong); }
.tick { position: absolute; top: 0; font-size: .62rem; color: var(--muted); transform: translateX(-50%); padding-top: 5px; font-variant-numeric: tabular-nums; }
.tick i { position: absolute; top: 0; left: 50%; width: 1px; height: 4px; background: var(--line-strong); }

/* ------------------------------------------------------------ family chips + lifted row */
.famchip {
  display: inline-block; font-size: .7rem; color: var(--ink-soft);
  background: var(--surface-2); border: 1px solid var(--line);
  border-radius: var(--radius-sm); padding: .22rem .6rem; margin: 0 .4rem .4rem 0;
}
.famchip b { color: var(--ink); }

.lifted { border: 1px solid var(--line); border-radius: var(--radius-sm); background: var(--surface-2); padding: .5rem .7rem; margin-bottom: .6rem; }
.lifted-lab { font-size: .72rem; font-weight: 700; color: var(--acc-sulfatase); margin-bottom: .35rem; }
.lifted-lab span { font-weight: 400; color: var(--muted); }
.lifted-row { display: flex; gap: 1rem; flex-wrap: wrap; font-size: .7rem; color: var(--muted); }
.lifted-cell i { width: 11px; height: 11px; border-radius: 2px; display: inline-block; margin-right: 5px; vertical-align: -1px; border: 1px solid rgba(0,0,0,.1); }

/* ------------------------------------------------------------ sulfatase context */
.sulctx { border: 1px solid var(--line); border-left: 5px solid var(--acc-sulfatase); border-radius: var(--radius-sm); background: var(--surface-2); padding: .7rem .9rem; margin-bottom: .7rem; }
.sulctx-head { font-size: .62rem; text-transform: uppercase; letter-spacing: 1.1px; color: var(--acc-sulfatase); font-weight: 800; margin-bottom: .45rem; }
.sulctx-comp { font-size: .74rem; color: var(--ink-soft); margin-top: .5rem; }
.src-chip { display: inline-block; margin-top: .55rem; font-size: .68rem; background: var(--surface-2); border: 1px solid var(--line); color: var(--muted); padding: .18rem .5rem; border-radius: var(--radius-sm); }

/* ------------------------------------------------------------ locus */
.locus {
  border: 1px solid var(--line-strong);
  border-radius: var(--radius);
  padding: .9rem 1rem 1rem;
  background: var(--surface);
  overflow-x: auto;
}
.locus-meta { display: flex; gap: 1.5rem; flex-wrap: wrap; margin-bottom: .7rem; font-size: .78rem; }
.locus-meta div span { color: var(--muted); display: block; font-size: .64rem; text-transform: uppercase; letter-spacing: .6px; }
.legend { display: flex; gap: .9rem; flex-wrap: wrap; margin-top: .7rem; font-size: .7rem; color: var(--muted); align-items: center; }
.legend i { width: 11px; height: 11px; border-radius: 2px; display: inline-block; margin-right: 5px; vertical-align: -1px; }
.empty { color: var(--muted); padding: 1.6rem; text-align: center; font-size: .78rem; }

.tip {
  position: fixed; background: var(--navy-900); color: #fff;
  padding: .55rem .7rem; border-radius: var(--radius-sm);
  font-size: .7rem; line-height: 1.5; pointer-events: none;
  opacity: 0; transition: opacity .1s; max-width: 340px; z-index: 60;
  box-shadow: var(--shadow-lg);
}
.tip b { color: #7cc4f0; }
.tip .dual { color: #f4a3cd; }

/* ------------------------------------------------------------ context chips */
.mut { color: var(--faint); }
.up { color: #0f766e; }
.down { color: #5a6b7a; }
.ok { color: #1b7f45; font-weight: 600; }
.bad { color: #c0392b; font-weight: 700; }

/* ------------------------------------------------------------ footer (dark) */
footer {
  border-top: 3px solid var(--acc-cazyme);
  background: linear-gradient(180deg, var(--navy-900), var(--navy-ink));
  color: var(--chrome-muted);
  padding: 1.3rem 1.6rem 2.4rem;
}
footer h3 { font-size: .66rem; text-transform: uppercase; letter-spacing: 1.4px; color: #cfe3f0; margin: .6rem 0 .55rem; font-weight: 800; }
footer .prov { display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); gap: .7rem 1.5rem; }
footer .prov div { border-left: 2px solid var(--chrome-line); padding-left: .6rem; }
footer .prov div span { display: block; color: #dbe9f2; font-weight: 650; word-break: break-all; }
footer code { font-family: var(--mono); font-size: .68rem; background: rgba(255,255,255,.10); color: #bfe0f5; padding: 1px 4px; border-radius: 3px; }
footer .source-chip { background: rgba(255,255,255,.06); border-color: var(--chrome-line); color: var(--chrome-muted); }
footer .source-chip.muted { background: transparent; color: #6e8192; }

code { font-family: var(--mono); font-size: .72rem; background: var(--code-bg); color: var(--head-ink); padding: 1px 4px; border-radius: 3px; }

details summary { cursor: pointer; }
details > summary { font-size: .76rem; color: var(--acc-cazyme); font-weight: 650; }
details.tight > summary { margin-bottom: .3rem; }

/* ------------------------------------------------------------ responsive */
@media (max-width: 1080px) {
  .layout { grid-template-columns: 210px minmax(0,1fr); }
  .genomerow { grid-template-columns: 74px 1fr 52px; }
  .caxis { grid-template-columns: 74px 1fr 52px; }
  .class-summary { grid-template-columns: repeat(3, minmax(0,1fr)); }
}
@media (max-width: 820px) {
  .layout { grid-template-columns: 1fr; }
  .sidebar { position: static; height: auto; border-right: 0; border-bottom: 1px solid var(--chrome-line); }
  .sidebar .nav-groups { display: flex; flex-wrap: wrap; gap: .1rem .3rem; }
  .sidebar .nav-groups .nav-group { margin-bottom: 0; }
  .nav-group .nav-links { flex-direction: row; flex-wrap: wrap; }
  .nav-link { border-left: 0; border-bottom: 2px solid transparent; border-radius: 0; padding: .3rem .5rem; }
  .nav-link.active { border-bottom-color: #7cc4f0; }
  .content { padding: .9rem .8rem 2rem; }
  .ccells { grid-template-columns: repeat(6, minmax(84px,1fr)); overflow-x: auto; padding-bottom: 3px; }
}
/* Respect a reader who has asked the OS to reduce motion: drop the smooth
   scrolling and transitions that would otherwise animate on their behalf. */
@media (prefers-reduced-motion: reduce) {
  *, *::before, *::after {
    animation-duration: .001ms !important;
    animation-iteration-count: 1 !important;
    transition-duration: .001ms !important;
    scroll-behavior: auto !important;
  }
}

/* ------------------------------------------------------------ dark theme */
[data-theme="dark"] {
  --bg: #0b1420;
  --surface: #101b28;
  --surface-2: #152230;
  --ink: #dbe6ef;
  --ink-soft: #aebfcd;
  --muted: #8195a6;
  --faint: #5f7487;
  --line: #223240;
  --line-strong: #3a5063;
  --head-ink: #e8f1f8;
  --row-hover: #1c2b3a;
  --sel-bg: #1f3346;
  --hatch-a: #131f2b;
  --hatch-b: #0d1620;
  --dl-hover: #1c2b3a;
  --code-bg: rgba(160,190,215,.14);
  --badge-annotation-bg: #16304a;  --badge-annotation-bd: #2a5275;
  --badge-context-bg: #2a2350;     --badge-context-bd: #4a3f8a;
  --badge-derived-bg: #123a37;     --badge-derived-bd: #1f5c56;
  --badge-prediction-bg: #2c3a20;  --badge-prediction-bd: #4a6334;
  --badge-genome-bg: #123241;      --badge-genome-bd: #1e5368;
  --shadow: 0 1px 2px rgba(0,0,0,.45), 0 4px 14px rgba(0,0,0,.35);
  --shadow-lg: 0 8px 30px rgba(0,0,0,.55);
}

[data-theme="dark"] .up { color: #6fc9b6; }
[data-theme="dark"] .down { color: #93a6b6; }
[data-theme="dark"] .hc { color: #dbe6ef; }
[data-theme="dark"] .tip,
[data-theme="dark"] footer { color-scheme: dark; }
[data-theme="dark"] .locus, [data-theme="dark"] .lc-gene,
[data-theme="dark"] .bar { color-scheme: dark; }
"""

JS = r"""
const G = REPORT_DATA;
const PX_PER_KB = G.scale.px_per_kb;
const COL = G.scale.colours, LBL = G.scale.labels;
// The one display mapping for a MAG id. Every visible label, tooltip, legend,
// axis and selector option goes through this; every join, Map key and filter
// value keeps the raw id. Falling back to the raw id keeps a genome visible
// even if it were somehow absent from the manifest.
const magLabel = id => (G.mag_labels && G.mag_labels[id]) || id;
// Honour the OS reduced-motion setting for programmatic scrolling.
const prefersReducedMotion = (() => { try {
  return window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
} catch(e){ return false; } })();
const scrollToEl = el => { if (el) el.scrollIntoView({behavior: prefersReducedMotion ? 'auto' : 'smooth'}); };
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

// ---------------------------------------------------------------- export
// Every panel's underlying data is downloadable in TSV and CSV. Figures that
// are drawn as real inline SVG are exported natively, as SVG and rasterised
// PNG. Figures that are laid out in HTML (bar lists, div-grid heatmaps) have
// no portable vector form, so their image buttons report this rather than
// downloading a blank or non-rasterisable file — the data downloads remain.
//
// Earlier this wrapped the live element in an SVG foreign-object snapshot.
// That produced files no browser would rasterise reliably and no tool could
// edit, so it was removed in favour of the native path.

function notify(msg){
  // Transient, visible, self-contained feedback. No external assets, no
  // persistent DOM, and nothing an SVG export could choke on.
  let tip = document.getElementById('afl-notify');
  if (!tip){
    tip = document.createElement('div');
    tip.id = 'afl-notify';
    tip.setAttribute('role', 'status');
    tip.style.cssText = 'position:fixed;left:50%;bottom:24px;transform:translateX(-50%);' +
      'background:#1c2530;color:#fff;padding:9px 14px;border-radius:8px;z-index:9999;' +
      'font:13px/1.4 system-ui,sans-serif;box-shadow:0 6px 24px rgba(0,0,0,.35);' +
      'max-width:min(90vw,480px);opacity:0;transition:opacity .15s ease';
    document.body.appendChild(tip);
  }
  tip.textContent = msg;
  tip.style.opacity = '1';
  clearTimeout(tip._t);
  tip._t = setTimeout(() => { tip.style.opacity = '0'; }, 3200);
}

function saveBlob(blob, filename){
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url; a.download = filename;
  document.body.appendChild(a); a.click();
  document.body.removeChild(a);
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

const stamp = () => (G.run_id || 'report');

function saveTSV(rows, filename){
  // rows: array of arrays. Tabs are stripped from cell values rather than
  // quoted, because a canonical TSV has no quoting convention and a stray tab
  // would silently shift a column.
  const text = rows.map(r => r.map(c =>
    String(c === null || c === undefined ? '' : c).replace(/[\t\r\n]+/g, ' ')
  ).join('\t')).join('\n') + '\n';
  saveBlob(new Blob([text], {type: 'text/tab-separated-values'}), filename);
}

function saveCSV(rows, filename){
  // RFC-4180: quote any cell that needs it, double internal quotes.
  const text = rows.map(r => r.map(c => {
    c = String(c === null || c === undefined ? '' : c);
    return /[",\r\n]/.test(c) ? '"' + c.replace(/"/g, '""') + '"' : c;
  }).join(',')).join('\n') + '\n';
  saveBlob(new Blob([text], {type: 'text/csv'}), filename);
}

// Read a rendered HTML table back into rows. Using the DOM rather than the
// source data means the export always matches what is on screen, including
// the active filter, sort and tier.
function tableToRows(tableEl){
  return [...tableEl.querySelectorAll('tr')].map(tr =>
    [...tr.querySelectorAll('th,td')].map(c => c.textContent.trim())
  ).filter(r => r.length);
}

// Hide or show one column. Hiding a cell in every row independently would
// misalign a row that spans columns, so cells carrying a colspan are laid out
// by their starting index among the visible cells instead. Only the target
// column is touched: re-writing the class on every cell would clear the other
// columns the reader had already switched off.
function colToggle(id, index, show){
  const el = tableIn(id);
  if (!el) return;
  const rows = [...el.querySelectorAll('tr')];
  rows.forEach(tr => {
    let seen = 0;
    [...tr.children].forEach(c => {
      const span = c.colSpan || 1;
      const start = seen;
      seen += span;
      if (start > index && start < index + span) return; // covered by a span
      if (start === index) c.classList.toggle('col-off', !show);
    });
  });
  // The chooser is the only place that knows the column names, so the "n/m"
  // readout is driven from its own checkboxes.
  const picker = document.querySelector('.colpick[data-for="' + id + '"]');
  if (picker){
    const boxes = picker.querySelectorAll('input[data-col]');
    const on = [...boxes].filter(b => b.checked).length;
    picker.querySelector('summary').textContent = 'Columns (' + on + '/' + boxes.length + ')';
  }
}

// ------------------------------------------------- in-place header sorting
// The observation tables are built server-side, so their rows are already in
// the DOM. Sorting therefore reorders the <tr> elements rather than re-render,
// which keeps the column chooser's hidden-column state and the <colgroup>
// widths exactly as the reader left them.
//
// Three details make this correct against these tables rather than in general:
//   * a numeric column is compared numerically, so 0.9 sorts above 0.10 and a
//     coverage of 9 does not land between 1 and 2;
//   * the dash the report prints for an absent value sorts last rather than
//     first, so a partly populated column does not open on a wall of blanks;
//   * ties fall back to the row's original position, so a re-sort is stable and
//     repeated clicks cannot shuffle equal rows.
function sortTable(th){
  const table = th.closest('table');
  const tbody = table.tBodies[0];
  if (!tbody) return;
  const index = +th.dataset.sort;
  const numeric = th.dataset.num === '1';
  const rows = [...tbody.rows];
  const key = row => (row.cells[index] ? row.cells[index].textContent : '').trim();
  const dir = th.classList.contains('sort-asc') ? -1 : 1;
  const pos = new Map(rows.map((r, i) => [r, i]));
  const num = s => {
    const v = parseFloat(s.replace(/[^0-9.eE+-]/g, ''));
    return isNaN(v) ? null : v;
  };
  const dash = s => /^[—\-–—]+$/.test(s) || s === '';
  rows.sort((a, b) => {
    const ka = key(a), kb = key(b);
    if (numeric){
      const na = num(ka), nb = num(kb);
      // Missing values always sink, in both directions, so a descending sort
      // surfaces the largest real observation rather than a block of dashes.
      if (na === null && nb === null) return pos.get(a) - pos.get(b);
      if (na === null) return 1;
      if (nb === null) return -1;
      if (na !== nb) return (na - nb) * dir;
      return pos.get(a) - pos.get(b);
    }
    if (dash(ka) !== dash(kb)) return dash(ka) ? 1 : -1;
    if (ka === kb) return pos.get(a) - pos.get(b);
    return ka.localeCompare(kb, undefined, {numeric: true}) * dir;
  });
  table.querySelectorAll('thead th[data-sort]').forEach(h =>
    h.classList.remove('sort-asc', 'sort-desc'));
  th.classList.add(dir === 1 ? 'sort-asc' : 'sort-desc');
  rows.forEach(r => tbody.appendChild(r));
}

document.querySelectorAll('th[data-sort]').forEach(th =>
  th.addEventListener('click', () => sortTable(th)));

function tableIn(id){
  // Resolve the <table> for a container id wherever the id lives: on the
  // .tbl-wrap/<div>, on the <table> itself, or on the <tbody>. (gsum, the
  // atlas tbody and the sulfatase bodies carry their id on the tbody; the
  // layer tables carry it on the wrapper.) Without this the TSV/CSV buttons
  // on any tbody-id table silently no-op.
  const el = document.getElementById(id);
  if (!el) return null;
  const nested = document.querySelector('#' + id + ' table');
  if (nested) return nested;
  if (el.tagName === 'TABLE') return el;
  const wrap = el.closest('.tbl-wrap, .wrap');
  const tbl = wrap && wrap.querySelector('table');
  return tbl && tbl.contains(el) ? tbl : null;
}

function exportTable(id, filename){
  const el = tableIn(id);
  if (!el) return;
  saveTSV(tableToRows(el), filename);
}

function exportTableCSV(id, filename){
  const el = tableIn(id);
  if (!el) return;
  saveCSV(tableToRows(el), filename);
}

// -- SVG-native export (locus, proteome histogram): serialize the <svg>.
function _svgEl(selector){
  const el = document.querySelector(selector);
  return el && el.querySelector ? (el.tagName === 'svg' ? el : el.querySelector('svg')) : null;
}
function pinSVG(svg){
  // Give a clone explicit width/height from its viewBox. An exported SVG with
  // only viewBox + width="100%" has no intrinsic size, so an <img> rasterises
  // it at 0×0 — the classic "PNG is blank" failure.
  const vb = (svg.getAttribute('viewBox') || '').split(/[ ,]+/).map(Number);
  if (vb.length === 4 && vb[2] > 0 && vb[3] > 0){
    svg.setAttribute('width', vb[2]);
    svg.setAttribute('height', vb[3]);
  }
  return svg;
}
function svgBlob(svg, background){
  const clone = svg.cloneNode(true);
  clone.setAttribute('xmlns', 'http://www.w3.org/2000/svg');
  if (background) clone.setAttribute('style', 'background:' + background);
  return new Blob([new XMLSerializer().serializeToString(pinSVG(clone))], {type: 'image/svg+xml'});
}
function exportSvgPNG(svg, base){
  const clone = svg.cloneNode(true);
  clone.setAttribute('xmlns', 'http://www.w3.org/2000/svg');
  const src = new XMLSerializer().serializeToString(pinSVG(clone));
  const img = new Image();
  const url = URL.createObjectURL(new Blob([src], {type: 'image/svg+xml'}));
  img.onload = () => {
    const scale = 2;
    const canvas = document.createElement('canvas');
    const dw = img.width || 300, dh = img.height || 150;
    canvas.width = dw * scale; canvas.height = dh * scale;
    const ctx = canvas.getContext('2d');
    ctx.fillStyle = '#ffffff'; ctx.fillRect(0, 0, canvas.width, canvas.height);
    ctx.scale(scale, scale); ctx.drawImage(img, 0, 0);
    canvas.toBlob(b => saveBlob(b, base + '.png'));
    URL.revokeObjectURL(url);
  };
  img.src = url;
}

// Figure export: resolve the <svg> inside (or as) the element and export it
// natively. This is the reliable path — an SVG foreign-object wrapper is not
// rasterised by every browser, but a self-contained inline SVG always is.
function exportFigureSVG(id, base){
  const svg = _svgEl('#' + id);
  if (!svg) return;
  saveBlob(svgBlob(svg, '#ffffff'), base + '.svg');
}
function exportFigurePNG(id, base){
  const svg = _svgEl('#' + id);
  if (!svg) return;
  exportSvgPNG(svg, base);
}

function exportLocusSVG(){
  const svg = _svgEl('#locus');
  if (!svg) return;
  svg.setAttribute('style', 'background:#ffffff');
  saveBlob(svgBlob(svg, '#ffffff'),
           `archeaflow_${stamp()}_${(selected||'locus').replace('|','_')}.svg`);
}
function exportLocusPNG(){
  const svg = _svgEl('#locus');
  if (svg) exportSvgPNG(svg, `archeaflow_${stamp()}_${(selected||'locus').replace('|','_')}`);
}

// -- HTML-laid-out figure export. These panels are built from HTML (divs and
//    grids), not a single inline <svg>, so there is no portable vector file to
//    hand back. If a native <svg> is present it is exported; otherwise the
//    user is told plainly, instead of receiving an unusable file.
function exportElementSVG(id, base){
  const svg = _svgEl('#' + id);
  if (svg){ saveBlob(svgBlob(svg, '#ffffff'), base + '.svg'); return; }
  notify('This figure is drawn in HTML, not vector SVG, so there is no SVG '
    + 'file to download. Use the panel\u2019s TSV or CSV button for the data.');
}
function exportElementPNG(id, base){
  const svg = _svgEl('#' + id);
  if (svg){ exportSvgPNG(svg, base); return; }
  notify('This figure is drawn in HTML, not vector SVG, so it cannot be '
    + 'rasterised to PNG here. Use the panel\u2019s TSV or CSV button for the data.');
}

// Class composition and the subfamily distribution are built from the payload
// rather than the DOM: they are grids of divs, not tables.
function exportClassComposition(){
  const d = tierData();
  const rows = [['Genome', 'Genome ID', ...G.scale.cazy_classes, 'Total observations', 'Evidence tier']];
  G.cazyme.genomes.forEach(g => rows.push([
    magLabel(g), g, ...G.scale.cazy_classes.map(c => d.classes[g][c]), d.total[g], tier
  ]));
  saveTSV(rows, `archeaflow_${stamp()}_cazyme_class_${tier}.tsv`);
}

function exportClassCompositionCSV(){
  const d = tierData();
  const rows = [['Genome', 'Genome ID', ...G.scale.cazy_classes, 'Total observations', 'Evidence tier']];
  G.cazyme.genomes.forEach(g => rows.push([
    magLabel(g), g, ...G.scale.cazy_classes.map(c => d.classes[g][c]), d.total[g], tier
  ]));
  saveCSV(rows, `archeaflow_${stamp()}_cazyme_class_${tier}.csv`);
}

function exportTierEffect(fmt){
  // Read the rendered block rather than recomputing: the table IS the
  // definition of the block, so the download can never drift from the screen.
  // The growth bar is a presentation affordance carrying no number of its
  // own, so it is dropped from the export instead of shipping an empty column.
  const tbl = document.getElementById('tiereffect');
  if (!tbl) return;
  const rows = [...tbl.querySelectorAll('tr')].map(tr => [...tr.querySelectorAll('th,td')]
    .filter(c => !c.dataset.visual && !c.querySelector('.tierbar'))
    .map(c => c.textContent.trim()));
  const name = `archeaflow_${stamp()}_cazyme_tier_effect_by_class`;
  if (fmt === 'csv') saveCSV(rows, name + '.csv'); else saveTSV(rows, name + '.tsv');
}

function exportSulDistribution(){
  const rows = [['Genome','Genome ID','Total observations','Clustered','Isolated',
                 'Clustered (%)','Distinct subfamilies']];
  SU.genomes.forEach(g => {
    const d = SU.per_genome[g];
    rows.push([magLabel(g), g, d.total, d.clustered, d.isolated, d.clustered_pct, d.token_richness]);
  });
  saveTSV(rows, `archeaflow_${stamp()}_sulfatase_distribution.tsv`);
}

function exportSulDistributionCSV(){
  const rows = [['Genome','Genome ID','Total observations','Clustered','Isolated',
                 'Clustered (%)','Distinct subfamilies']];
  SU.genomes.forEach(g => {
    const d = SU.per_genome[g];
    rows.push([magLabel(g), g, d.total, d.clustered, d.isolated, d.clustered_pct, d.token_richness]);
  });
  saveCSV(rows, `archeaflow_${stamp()}_sulfatase_distribution.csv`);
}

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
      <td>${magLabel(c.genome_id)}</td><td><b>${c.cgc_id}</b></td>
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
  // body instead of collapsing into a pure arrowhead.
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

  const span = Math.max(Number(c.span_bp) || 0, 1);
  const trackW = (span / 1000) * pxPerKb;
  const W = trackW + G.scale.margin_l + G.scale.margin_r;
  const H = 132, cy = 74;
  const toX = bp => G.scale.margin_l + ((bp - c.start) / span) * trackW;

  let svg = `<svg viewBox="0 0 ${W} ${H}" width="${W}" height="${H}"
                  font-family="inherit" role="img">`;
  svg += `<line x1="${G.scale.margin_l}" y1="${cy}" x2="${G.scale.margin_l+trackW}"
                y2="${cy}" stroke="#b6c2cb" stroke-width="1.5"/>`;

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
    if (typeof sulSelected !== 'undefined' && sulSelected === g.gene_id){
      svg += `<polygon points="${arrow(x, w, cy, g.strand)}" fill="none"
                stroke="#123049" stroke-width="3.5" stroke-linejoin="round"/>`;
      svg += `<path d="M${x + w/2 - 5},${cy - 32} L${x + w/2},${cy - 38} `+
             `L${x + w/2 + 5},${cy - 32} Z" fill="#123049"/>`;
      svg += `<text x="${x + w/2}" y="${cy - 42}" font-size="9" fill="#123049"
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
      <div><span>Genome</span>${magLabel(c.genome_id)}</div>
      <div><span>Cluster</span>${c.cgc_id}</div>
      <div><span>Contig</span>${c.contig_id}</div>
      <div><span>Coordinates</span>${fmt(c.start)}–${fmt(c.end)}</div>
      <div><span>Span</span>${fmt(c.span_bp)} bp</div>
      <div><span>Genes</span>${c.n_genes}</div>
      <div><span>Scale</span>${pxPerKb} px / kb${pxPerKb !== G.scale.px_per_kb
        ? ' <b style="color:#3f4f5e">(zoomed)</b>' : ''}</div>
    </div>${svg}
    <div class="legend">${Object.keys(COL).map(k =>
      `<span><i style="background:${COL[k]}"></i>${LBL[k]}</span>`).join('')}
      <span style="margin-left:8px">● one dot above a gene per ADDITIONAL annotation
        it carries</span>
      ${atFloor ? '<span style="margin-left:8px;color:#3f4f5e">'+atFloor+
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
      ${g.annotation_raw ? '<br><br><span style="display:block;padding:6px 8px;border-radius:4px;background:#e8f4fb;color:#0e4c78;border:1px solid #c2e0f2;font-family:ui-monospace,SFMono-Regular,Menlo,monospace">Source annotation: '+g.annotation_raw+'</span>' : ''}`);
    el.onmouseleave = hideTip;
  });
}


// ---------------------------------------------------------------- CAZyme
let tier = 'consensus';
let display = 'count';
let heatMode = 'count';
let minPrev = 1;

function tierData(){ return G.cazyme.tiers[tier]; }

function renderGenomeSummary(){
  const rows = G.cazyme.genomes.map(g => {
    const con = G.cazyme.tiers.consensus, res = G.cazyme.tiers.resolved;
    const clusters = G.clusters.filter(c => c.genome_id === g);
    const sulf = clusters.reduce((s,c) => s + c.n_sulfatase, 0);
    const pr = G.proteome && G.proteome.summary[g];
    const prCells = pr
      ? `<td class="num" title="Median isoelectric point across all ${pr.n_proteins} proteins (${G.proteome.pi_method || 'method unstated'})">${
            pr.median_pI !== null ? pr.median_pI.toFixed(2) : '—'}</td>
         <td class="num" title="(D+E) as a fraction of all residues">${
            pr.acidic_fraction !== null ? (100*pr.acidic_fraction).toFixed(1)+'%' : '—'}</td>`
      : '';
    return `<tr data-g="${g}">
      <td class="mono"><b>${magLabel(g)}</b></td>
      <td class="num">${con.total[g]}</td>
      <td class="num">${res.total[g]}</td>
      <td class="num">${con.total[g] === 0 ? '—' : (res.total[g]/con.total[g]).toFixed(1)+'×'}</td>
      <td class="num">${G.cazyme.unclassified[g]}</td>
      <td class="num">${clusters.length}</td>
      <td class="num">${sulf}</td>
      ${prCells}
    </tr>`;
  }).join('');
  document.getElementById('gsum').innerHTML = rows;
  document.querySelectorAll('#gsum tr').forEach(tr => tr.onclick = () => {
    document.getElementById('gf').value = tr.dataset.g;
    selected = null; renderTable(); renderLocus();
    scrollToEl(document.getElementById('atlas'));
  });
}

function renderClassBars(){
  const d = tierData();
  const denomFor = g => display === 'count' ? G.cazyme.global_max : (d.total[g] || 1);

  document.getElementById('cbars').innerHTML = G.cazyme.genomes.map(g => {
    const total = d.total[g];
    const denom = denomFor(g);
    const segs = G.scale.cazy_classes.map(c => {
      const n = d.classes[g][c];
      if (!n) return '';
      const pct = total ? (100*n/total) : 0;
      return `<div class="seg" style="width:${100*n/denom}%;background:${G.scale.class_colours[c]}"
                data-g="${g}" data-c="${c}" data-n="${n}" data-p="${pct.toFixed(2)}"></div>`;
    }).join('');
    const cells = G.scale.cazy_classes.map(c => {
      const n = d.classes[g][c];
      const pct = total ? (100*n/total).toFixed(1) : '0.0';
      const suffix = display === 'proportion' ? ` <i>(${pct}%)</i>` : '';
      return `<span class="ccell${n ? '' : ' z'}"
                title="${magLabel(g)} · ${c} · ${n} observation(s) · ${pct}% · ${tier}">
                <i class="dot" style="background:${G.scale.class_colours[c]}"></i>
                <b>${c}</b> ${n}${suffix}</span>`;
    }).join('');

    return `<div class="genomerow">
      <span class="barlab" title="${g}">${magLabel(g)}</span>
      <div class="bartrack">${segs}</div>
      <span class="barval">${total}</span>
      <div class="ccells">${cells}</div>
    </div>`;
  }).join('');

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
      `<b>${magLabel(el.dataset.g)}</b><br>${el.dataset.c}<br>` +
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

  const cls = f => (f.match(/^[A-Z]+/) || ['?'])[0];
  const order = G.scale.cazy_classes;
  fams.sort((a, b) => {
    const ia = order.indexOf(cls(a)), ib = order.indexOf(cls(b));
    if (ia !== ib) return (ia < 0 ? 99 : ia) - (ib < 0 ? 99 : ib);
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
    body += `<tr><th title="${g}">${magLabel(g)}</th>`;
    prev = null;
    fams.forEach(f => {
      const c = cls(f);
      if (prev !== null && c !== prev) body += '<td class="hgap"></td>';
      const n = d.families[g][f] || 0;
      const pct = ((100*n/max)).toFixed(0);
      if (!n){
        body += `<td class="hc hz" title="${magLabel(g)} · ${f} · 0 observations · ${tier} tier"></td>`;
      } else {
        const a = heatMode === 'presence' ? .8 : .2 + .78*(n/max);
        body += `<td class="hc" style="background:rgba(44,127,184,${a});color:${
          a > .55 ? '#fff' : '#123049'}"
          title="${magLabel(g)} · ${f} · ${n} observation(s) · ${pct}% of the busiest cell · ${tier} tier"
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
  document.getElementById('hcount').innerHTML =
    `<b>${fams.length}</b> distinct families shown at <b>${tier}</b> tier, ` +
    `present in ≥${minPrev} genome(s) · families per class: ` +
    order.filter(c => byClass[c])
      .map(c => `<span title="${byClass[c]} distinct ${c} families are shown — "` +
        `not the number of ${c} observations, which is in the bars above` +
        ` style="color:${G.scale.class_colours[c]}">■</span> ${c} ${byClass[c]}`)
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
  const max = Math.max(1, ...SU.genomes.map(g => SU.per_genome[g].total));
  document.getElementById('suldist').innerHTML = SU.genomes.map(g => {
    const d = SU.per_genome[g];
    const cw = 100 * d.clustered / max, iw = 100 * d.isolated / max;
    return `<div class="genomerow" style="grid-template-columns:92px 1fr 150px">
      <span class="barlab" title="${g}">${magLabel(g)}</span>
      <div class="bartrack">
        <div class="seg" style="width:${cw}%;background:${SU.colours.clustered}"
             title="${magLabel(g)} · ${d.clustered} clustered · in a CAZyme gene cluster"></div>
        <div class="seg" style="width:${iw}%;background:${SU.colours.isolated}"
             title="${magLabel(g)} · ${d.isolated} isolated · not in any cluster"></div>
      </div>
      <span style="font-size:.72rem;color:var(--muted)"
            title="${d.clustered} clustered · ${d.isolated} isolated">
        <b style="color:var(--ink)">${d.total}</b> ·
        <b style="color:${SU.colours.clustered}">${d.clustered_pct}%</b> clustered
      </span></div>`;
  }).join('');
}

function renderSulEnrichment(){
  const rows = SU.enrichment.filter(e => e.inside > 0).map(e => {
    const ratio = e.inside_only
      ? '<span class="mut">inside only</span>'
      : (e.ratio >= 1.5 ? `<b class="up">${e.ratio}×</b>`
         : e.ratio <= 0.67 ? `<b class="down">${e.ratio}×</b>`
         : `${e.ratio}×`);
    const ctx = SU.cazy_context[e.token];
    const fams = ctx && ctx.families.length
      ? ctx.families.slice(0, 6).join(', ') +
        (ctx.families.length > 6 ? ` +${ctx.families.length - 6}` : '')
      : '<span class="mut">none annotated</span>';
    return `<tr><td class="mono"><b>${e.token}</b></td>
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

  const sorted = [...SU.tokens].sort((a, b) =>
    (totals[b] || 0) - (totals[a] || 0) || a.localeCompare(b));
  const top = sorted[0];
  const rest = sorted.slice(1);
  const restMax = Math.max(1, ...rest.map(k => Math.max(
    ...SU.genomes.map(g => SU.per_genome[g].tokens[k] || 0))));
  const topMax = Math.max(1, ...SU.genomes.map(g => SU.per_genome[g].tokens[top] || 0));
  const lifted = (totals[top] || 0) > 3 * restMax;
  const grid = lifted ? rest : sorted;

  let head = '<tr><th class="hcorner"></th>';
  grid.forEach(k => {
    head += `<th class="rot" title="${k} · family ${fam(k)} · ${totals[k]} observations"
      ><span>${k}</span></th>`;
  });
  head += '<th class="hgap"></th><th class="rot"><span>distinct subfamilies</span></th></tr>';

  let body = '';
  SU.genomes.forEach(g => {
    const d = SU.per_genome[g];
    body += `<tr><th title="${g}">${magLabel(g)}</th>`;
    grid.forEach(k => {
      const n = d.tokens[k] || 0;
      body += n
        ? (() => {
            const a = Math.min(1, .22 + .76*(n/restMax));
            return `<td class="hc" style="background:rgba(197,27,125,${a});color:${
              a > .55 ? '#fff' : '#123049'}"
              title="${magLabel(g)} · ${k} · ${n} observation(s) · family ${fam(k)}">${n}</td>`;
          })()
        : `<td class="hc hz" title="${magLabel(g)} · ${k} · 0 observations"></td>`;
    });
    body += `<td class="hgap"></td><td class="hc" style="background:var(--surface-2);color:var(--ink)"
      title="${magLabel(g)} · ${d.token_richness} distinct subfamilies — a count of labels, not a diversity index"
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
        return `<span class="lifted-cell" title="${magLabel(g)} · ${top} · ${n}">
          <i style="background:rgba(197,27,125,${Math.min(1,.22+.76*(n/topMax))})"></i>
          ${magLabel(g)} <b>${n}</b></span>`;
      }).join('') + '</div></div>';
  }

  document.getElementById('sulheat').innerHTML = liftedHtml +
    `<table class="heat"><thead>${head}</thead><tbody>${body}</tbody></table>`;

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
      <td class="mono" title="${o.genome_id}">${magLabel(o.genome_id)}</td><td class="code-cell"><code>${o.gene_id}</code></td>
      <td><b style="color:${SU.colours.clustered}">${o.token}</b></td>
      <td><b>${o.cgc_id}</b></td><td class="num">${c.span_bp.toLocaleString()}</td>
      <td class="num">${c.n_genes}</td>
      <td class="mut" style="font-size:.7rem">${comp}</td>
      <td class="mut" style="font-size:.7rem">${fams.join(', ') || '—'}</td></tr>`;
  }).join('');
  document.getElementById('sultbody').innerHTML = rows;

  const solo = SU.observations.filter(o => !o.clustered).map(o =>
    `<tr>
      <td class="mono" title="${o.genome_id}">${magLabel(o.genome_id)}</td>
      <td class="code-cell"><code>${o.gene_id}</code></td>
      <td><b style="color:${SU.colours.isolated}">${o.token || '—'}</b></td>
      <td class="mut" style="font-size:.7rem">${o.subfamily_assigned ? 'assigned' : 'family-level'}</td>
      <td class="num">${o.evalue !== '' && o.evalue != null ? o.evalue : '—'}</td>
      <td class="num">${o.coverage !== '' && o.coverage != null ? o.coverage : '—'}</td>
      <td class="code-cell">${o.database || '—'}</td>
      <td>${o.source_tool || '—'}</td></tr>`).join('');
  document.getElementById('sulfasolbody').innerHTML = solo;

  document.querySelectorAll('#sultbody tr').forEach(tr => tr.onclick = () => {
    selected = tr.dataset.key;
    sulSelected = tr.dataset.gene;
    renderTable(); renderLocus(); renderSulTable(); renderSulContext();
    scrollToEl(document.getElementById('neighbourhood'));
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
        <div><span>Genome</span>${magLabel(o.genome_id)}</div>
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

// ------------------------------------------------------------ sidebar spy
// Highlight the sidebar entry of the section currently on screen.
function initSidebarSpy(){
  const links = new Map();
  document.querySelectorAll('.nav-link').forEach(a => {
    const id = (a.getAttribute('href') || '').replace('#', '');
    if (id) links.set(id, a);
  });
  const sections = [...document.querySelectorAll('main section[id]')];
  if (!('IntersectionObserver' in window)){
    links.forEach(a => a.classList.add('active')); return;
  }
  const visible = new Set();
  const io = new IntersectionObserver(entries => {
    entries.forEach(e => {
      if (e.isIntersecting) visible.add(e.target.id);
      else visible.delete(e.target.id);
    });
    let current = null;
    for (const s of sections){ if (visible.has(s.id)){ current = s.id; break; } }
    if (!current) return;
    links.forEach(a => a.classList.remove('active'));
    const hit = links.get(current);
    if (hit) hit.classList.add('active');
  }, {rootMargin: '-20% 0px -65% 0px', threshold: [0]});
  sections.forEach(s => io.observe(s));
}

// ------------------------------------------------------------ theme toggle
function applyTheme(theme){
  document.documentElement.dataset.theme = theme;
  const btn = document.getElementById('theme-toggle');
  if (btn){
    btn.querySelector('.tt-icon').textContent = theme === 'dark' ? '☀' : '☾';
    btn.querySelector('.tt-label').textContent =
      theme === 'dark' ? 'Light theme' : 'Dark theme';
  }
}
(function(){
  let saved = null;
  try { saved = localStorage.getItem('archeaflow-theme'); } catch(e){}
  // With no explicit choice, honour the operating system's colour-scheme
  // preference rather than forcing light on a reader whose OS is dark.
  let theme;
  if (saved === 'dark' || saved === 'light'){
    theme = saved;
  } else {
    let prefersDark = false;
    try { prefersDark = window.matchMedia &&
      window.matchMedia('(prefers-color-scheme: dark)').matches; } catch(e){}
    theme = prefersDark ? 'dark' : 'light';
  }
  applyTheme(theme);
  document.getElementById('theme-toggle').onclick = () => {
    const next = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
    applyTheme(next);
    try { localStorage.setItem('archeaflow-theme', next); } catch(e){}
  };
})();

// ------------------------------------------------------- proteome (modern)
// pI distribution as a modern interactive area chart. Drawn client-side from
// G.proteome so it can carry a hover readout; all colours are literal hex so
// the SVG/PNG exports rasterise correctly. Areas are translucent fills over a
// shared axis; the dashed vertical line marks isoelectric point 5.
function renderPIExt(){
  const host = document.getElementById('pihist');
  if (!host || !G.proteome || !G.proteome.profile) return;
  const genomes = G.proteome.genomes || [];
  const summary = G.proteome.summary || {};
  const profile = G.proteome.profile;
  const bins = [...new Set(Object.values(profile).reduce((a, v) => a.concat(v), []).map(p => p[0]))].sort((a, b) => a - b);
  if (!bins.length) return;
  const series = {};
  let maxCount = 0;
  genomes.forEach(g => {
    const m = new Map((profile[g] || []).map(p => [p[0], p[1]]));
    series[g] = bins.map(b => m.get(b) || 0);
    const tot = (summary[g] && summary[g].n_proteins) || 1;
    series[g].forEach(c => maxCount = Math.max(maxCount, c / tot));
  });
  const PICO = ['#2c7fb8', '#c51b7d', '#0f766e', '#7a8a2b', '#6d4c9f', '#3a7d44'];
  const colorOf = {};
  genomes.forEach((g, i) => colorOf[g] = PICO[i % PICO.length]);

  const W = 1120, H = 380, pl = 58, pr = 24, pt = 24, pb = 48;
  const pw = W - pl - pr, ph = H - pt - pb;
  const lo = bins[0], hi = bins[bins.length - 1];
  const yTop = Math.ceil(maxCount * 100) / 100 || 0.02;
  const X = b => pl + pw * (b - lo) / (hi - lo);
  const Y = v => pt + ph * (1 - v / yTop);
  const F = g => c => c / ((summary[g] && summary[g].n_proteins) || 1);

  let svg = '<svg id="pihist-svg" viewBox="0 0 ' + W + ' ' + H + '" role="img" ' +
    'aria-label="Fraction of predicted proteins per isoelectric point bin, per genome">';
  svg += '<rect x="0" y="0" width="' + W + '" height="' + H + '" fill="#ffffff"/>';
  for (let k = 0; k <= 5; k++){
    const fr = yTop * k / 5, yy = Y(fr);
    svg += '<line x1="' + pl + '" y1="' + yy.toFixed(1) + '" x2="' + (W - pr) + '" y2="' + yy.toFixed(1) + '" stroke="#d6e0e8" stroke-width="1"/>';
    svg += '<text x="' + (pl - 8) + '" y="' + (yy + 4).toFixed(1) + '" text-anchor="end" font-size="11" fill="#60707f">' + Math.round(fr * 100) + '%</text>';
  }
  // Label every 0.5 pI unit. The profile is binned at 0.2, so 51 labels would
  // sit ~22px apart on this canvas and overprint; the earlier filter compared a
  // value to itself and so passed every bin through.
  const labelStride = Math.max(1, Math.round((bins.length - 1) / Math.max(1, (hi - lo) / 0.5)));
  bins.filter((_, i) => i % labelStride === 0 || i === bins.length - 1)
      .forEach(b => svg += '<text x="' + X(b).toFixed(1) + '" y="' + (H - pt - 2) + '" text-anchor="middle" font-size="11" fill="#60707f">' + (+b).toFixed(1) + '</text>');
  svg += '<text x="' + (pl + pw) + '" y="' + (pt - 6) + '" text-anchor="end" font-size="12" fill="#17232e" font-weight="700">Fraction of the predicted protein inventory</text>';
  svg += '<text x="' + (pl + pw / 2) + '" y="' + (H - 8) + '" text-anchor="middle" font-size="12" fill="#17232e">Predicted isoelectric point</text>';
  const ax = X(5.0);
  svg += '<line x1="' + ax.toFixed(1) + '" y1="' + pt + '" x2="' + ax.toFixed(1) + '" y2="' + (H - pt) + '" stroke="#0a1a27" stroke-dasharray="5 4" stroke-width="1.4"/>';
  svg += '<text x="' + (ax + 6).toFixed(1) + '" y="' + (pt + 12) + '" font-size="11" fill="#17232e" font-weight="700">isoelectric point 5 — acidic threshold</text>';

  genomes.forEach(g => {
    const d = 'M' + X(bins[0]).toFixed(1) + ',' + Y(F(g)(series[g][0])).toFixed(1) +
      bins.slice(1).map((b, i) => ' L' + X(b).toFixed(1) + ',' + Y(F(g)(series[g][i + 1])).toFixed(1)).join('');
    svg += '<path d="' + d + '" fill="none" stroke="' + colorOf[g] + '" stroke-width="2.2" stroke-linejoin="round" stroke-linecap="round" data-g="' + g + '"/>';
    svg += '<path d="' + d + ' L' + X(bins[bins.length - 1]).toFixed(1) + ',' + Y(0) + ' L' + X(bins[0]).toFixed(1) + ',' + Y(0) + ' Z" fill="' + colorOf[g] + '" fill-opacity="0.07" stroke="none"/>';
  });
  svg += '<rect x="' + pl + '" y="' + pt + '" width="' + pw + '" height="' + ph + '" fill="transparent" data-hit="1"/>';
  svg += '</svg>';
  host.innerHTML = svg;

  const svgEl = host.querySelector('svg');
  const vbW = (svgEl.viewBox && svgEl.viewBox.baseVal && svgEl.viewBox.baseVal.width) || W;
  const vbH = (svgEl.viewBox && svgEl.viewBox.baseVal && svgEl.viewBox.baseVal.height) || H;
  let hl = null;
  svgEl.addEventListener('mousemove', e => {
    const r = svgEl.getBoundingClientRect();
    const vbx = (e.clientX - r.left) * (vbW / r.width);
    const near = bins.reduce((m, x) => Math.abs(x - (lo + (vbx - pl) / pw * (hi - lo))) < Math.abs(x - m) ? x : m, bins[0]);
    if (!hl){
      hl = document.createElementNS('http://www.w3.org/2000/svg', 'line');
      hl.setAttribute('stroke', '#8aa0b3'); hl.setAttribute('stroke-width', '1');
      hl.setAttribute('stroke-dasharray', '3 3'); svgEl.appendChild(hl);
    }
    hl.setAttribute('x1', X(near)); hl.setAttribute('x2', X(near));
    hl.setAttribute('y1', pt); hl.setAttribute('y2', H - pt);
    const i = bins.indexOf(near);
    const rows = genomes.map(g =>
      '<div style="display:flex;justify-content:space-between;gap:1.2rem;align-items:center">' +
      '<span><i style="display:inline-block;width:9px;height:9px;border-radius:50%;background:' + colorOf[g] + ';margin-right:.45rem"></i>' + g + '</span>' +
      '<b>' + (F(g)(series[g][i]) * 100).toFixed(1) + '%</b></div>').join('');
    showTip(e, '<div style="font-size:12px;min-width:230px"><b style="color:#17232e">Isoelectric point ' + near.toFixed(2) + '</b>' + rows + '</div>');
  });
  svgEl.addEventListener('mouseleave', hideTip);
}

renderTable(); renderLocus(); renderCazyme(); renderSulfatase(); renderPIExt(); initSidebarSpy();
"""


def render(clusters, genes, cazyme, sulfatase, proteome, provenance, sources, notes,
           layers: Optional[dict] = None, catalog_rows: Optional[list] = None,
           unmapped: Optional[list] = None,
           companions: Optional[list] = None,
           mag_rows: Optional[list] = None,
           comparative_summary: Optional[dict] = None) -> str:
    """Assemble the self-contained HTML document."""
    genomes = sorted({c["genome_id"] for c in clusters})
    layers = layers or {}
    catalog_rows = catalog_rows or []
    companions = companions or []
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

    # Widest resolved class sets the shared width scale for the growth bars, so
    # two classes are comparable by eye rather than each normalised to itself.
    max_resolved = max((e["resolved"] for e in class_effect), default=0) or 1

    # The authoritative Bin-label map is built before the sections so every
    # server-side builder and the client payload render one identical label.
    mag_labels = build_mag_labels(mag_rows)

    def effect_row(e):
        added = e["resolved"] - e["consensus"]
        cls = e["cls"]
        base_w = 100.0 * e["consensus"] / max_resolved
        add_w = 100.0 * added / max_resolved
        bar = (f'<div class="tierbar" title="{cls}: {e["consensus"]} consensus, '
               f'{added} added by the resolved tier, {e["resolved"]} resolved total">'
               f'<span class="tierbar-base" style="width:{base_w:.2f}%"></span>'
               f'<span class="tierbar-add" style="width:{add_w:.2f}%"></span>'
               f'</div>')
        if e["min_ratio"] is None:
            span = ('<td class="num">—</td><td class="num">—</td>'
                    '<td class="wrap-cell" style="color:var(--muted)">no genome has '
                    'a consensus observation in this class</td>')
        else:
            note = ""
            if e["max_is_poorest"] and e["max_ratio"] >= 1.5 * e["min_ratio"]:
                note = (f' — the largest inflation falls on '
                        f'<b>{html.escape(mag_label(mag_labels, e["max_genome"]))}</b>, '
                        f'which has the least {cls}')
            excluded = (f' · {e["no_consensus"]} genome(s) excluded from the ratio '
                        f'(no consensus observation)' if e["no_consensus"] else "")
            span = (f'<td class="num">{e["min_ratio"]:.1f}×</td>'
                    f'<td class="num">{e["max_ratio"]:.1f}×</td>'
                    f'<td class="wrap-cell" style="color:var(--muted)" '
                    f'title="{html.escape(str(e["max_genome"]))}">'
                    f'{html.escape(mag_label(mag_labels, e["max_genome"]))}{note}{excluded}</td>')
        return (f'<tr><td><span class="cls-swatch tbl-{cls.lower()}"></span><b>{cls}</b></td>'
                f'<td class="num">{e["consensus"]}</td>'
                f'<td class="num">{e["resolved"]}</td>'
                f'<td class="num">{"+" if added > 0 else ""}{added}</td>'
                f'<td class="tierbar-cell">{bar}</td>{span}</tr>')

    effect_table = "".join(effect_row(e) for e in class_effect)

    gh_sentence = (
        f'The effect is concentrated in <b>glycoside hydrolases</b>: GH counts rise '
        f'from {gh["consensus"]} to {gh["resolved"]} across these genomes, and the '
        f'per-genome inflation runs {gh["min_ratio"]:.1f}× to {gh["max_ratio"]:.1f}×. '
        if gh else "")

    su_total = sulfatase["total"]
    su_clustered = sulfatase["clustered"]
    su_pct = sulfatase["clustered_pct"]
    su_genomes = sulfatase["genomes_with_sulfatase"]
    su_substrate = sources.get("substrate_coverage", "coverage not determined")

    # Headers only where the data exists: a canonical directory built before
    # schema 0.7.0 has no proteome layer, and the table should be two columns
    # narrower rather than two columns of em-dashes.
    proteome_headers = (
        '<th class="tbl-coordinate num" title="Median isoelectric point across every '
        'predicted protein. The proteome background these enzymes sit in.">'
        'Median isoelectric point</th>'
        '<th class="tbl-coordinate num" title="Aspartate and glutamate residues as a '
        'percentage of all residues.">'
        'Acidic residues (aspartate + glutamate) (%)</th>') if proteome else ""

    # A canonical directory without the proteome layer omits the section
    # entirely: an empty panel invites a reader to think the measurement was
    # attempted and produced nothing.
    proteome_section = build_proteome_section(proteome, mag_labels)

    row_counts = (f'{sum(1 for _ in cazyme["genomes"])} genomes · '
                  f'{n_observations} CAZyme rows · {len(genes)} CGC gene rows')

    class_legend = "".join(
        f'<span><i style="background:{CLASS_COLOURS[c]}"></i>{c}</span>'
        for c in CAZY_CLASSES)

    payload = {
        "clusters": clusters,
        "genes": genes,
        "run_id": run.get("run_id_short", "report"),
        "mag_labels": mag_labels,
        "proteome": proteome,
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

    db_rows = "".join(
        f'<div><span>{html.escape(name)}</span>'
        f'{html.escape((entry.get("fingerprint") or entry.get("status", "unknown"))[:16])}'
        f'{" (content fingerprint)" if entry.get("fingerprint") else ""}</div>'
        for name, entry in sorted(databases.items())
    ) or "<div><i>no database provenance recorded</i></div>"

    notes_html = ""
    if notes:
        items = "".join(f"<li><code>{html.escape(n)}</code></li>" for n in notes[:12])
        notes_html = (
            '<h3 style="margin-top:22px;color:#94530a">Cross-check</h3>'
            '<p>The report derives family counts from '
            '<code>cazyme_table</code> so the tier control works from one file. '
            'Those counts were compared against the canonical matrices and '
            f'<b>{len(notes)} disagreement(s)</b> were found:</p>'
            f'<ul>{items}</ul>')

    total_sulfatase = sum(c["n_sulfatase"] for c in clusters)

    # Newly integrated sections, built server-side from the optional layers.
    # Comparative genomics is deliberately NOT built here: its metrics are out
    # of scope for this report and the raw tables stay in the data catalog.
    funcscan_section = build_funcscan_section(layers.get("funcscan"), mag_labels)
    mag_inventory_section = build_mag_inventory_section(mag_rows or [], cazyme,
                                                        clusters, proteome,
                                                        mag_labels)
    comparative_scope_note = build_comparative_scope_note(comparative_summary or {},
                                                          mag_rows)
    substrate_section = build_substrate_section(layers.get("substrate"), mag_labels)
    cgc_matrices_section = build_cgc_matrices_section(layers.get("cgc_matrices"), mag_labels)
    catalog_section = build_catalog_section(catalog_rows, unmapped or [])

    # Sidebar navigation: grouped like MultiQC, entries present only for the
    # sections that actually render, each carrying its domain accent.
    def nlink(sid, label, acc):
        return (f'<a class="nav-link" data-acc href="#{sid}" '
                f'style="--acc:var(--{acc})">{label}</a>')

    def nav_group(title, links, open_=True):
        state = " open" if open_ else ""
        return (f'<details class="nav-group"{state}><summary>{title}</summary>'
                f'<div class="nav-links">{"".join(links)}</div></details>')

    cazyme_nav = [nlink("maginventory", "MAG inventory", "acc-genomes"),
                  nlink("genomes", "Genome summary", "acc-genomes"),
                  nlink("repertoire", "Repertoire", "acc-cazyme"),
                  nlink("families", "Families", "acc-cazyme")]
    if substrate_section:
        cazyme_nav.append(nlink("substrate", "Substrate associations", "acc-substrate"))

    cgc = [nlink("atlas", "CGC Atlas", "acc-cgc"),
           nlink("neighbourhood", "Neighbourhood", "acc-cgc")]
    if cgc_matrices_section:
        cgc.append(nlink("cgcmatrices", "CGC matrices", "acc-cgc"))

    # Genomes & QC (genome summary, Dataset & QC, MAG recovery, Validation) is
    # intentionally absent: that whole group now lives in the MultiQC report,
    # which already aggregates QUAST, CheckM2, Kraken2, BUSCO and the RNA QC
    # summary. This report covers the CAZyme story only.
    groups = [
        nav_group("Overview", [nlink("overview", "How to read", "acc-overview"),
                               nlink("provenance", "Provenance", "acc-provenance")]),
    ]
    if proteome_section:
        groups.append(nav_group("Proteome",
                                [nlink("proteome", "Proteome background", "acc-proteome")]))
    groups.append(nav_group("CAZyme", cazyme_nav))
    groups.append(nav_group("Sulfatases",
                            [nlink("sulfatase", "Sulfatase landscape", "acc-sulfatase")]))
    groups.append(nav_group("CGC", cgc))
    if funcscan_section:
        groups.append(nav_group("FUNCScan",
                                [nlink("funcscan", "AMP · ARG · BGC", "acc-funcscan")]))
    groups.append(nav_group("Data catalog",
                            [nlink("catalog", "Data catalog", "acc-catalog")]))
    if companions:
        groups.append(nav_group("Other reports",
                                [nlink("companions", "Companion reports",
                                       "acc-overview")]))
    nav_html = "".join(groups)

    catalog_verified = catalog_rows and not (unmapped or [])
    footer_catalog = (
        '<h3 style="margin-top:22px">Data catalog</h3>'
        '<div class="prov">'
        f'Manifest: REPORT_CATALOG. {sum(1 for r in catalog_rows if r["present"])} of '
        f'{len(catalog_rows)} canonical files present; '
        f'{"zero orphan tables" if catalog_verified else f"{len(unmapped)} produced-but-unmapped file(s)"}.'
        '</div>') if catalog_rows else ""

    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>ArcheaFlow — CAZyme &amp; Carbohydrate Functional Landscape</title>
<style>{CSS}</style></head><body>

<header class="topbar">
  <div class="topbar-inner">
    <div class="brand">ArcheaFlow <b>· Genomics functional landscape</b></div>
    <h1>CAZyme &amp; Carbohydrate <em>Functional Landscape</em></h1>
    <div class="sub">{len(clusters)} carbohydrate gene clusters across {len(genomes)} genomes ·
      {len(genes)} clustered genes · {total_sulfatase} carrying a sulfatase annotation ·
      run <code>{html.escape(run.get('run_id_short','unknown'))}</code></div>
    <button class="theme-toggle" id="theme-toggle" type="button"
      title="Toggle light / dark theme (saved for next visit)">
      <span class="tt-icon" aria-hidden="true">☾</span>
      <span class="tt-label">Dark theme</span>
    </button>
  </div>
</header>

<div class="layout">
<aside class="sidebar">
  <div class="side-brand">Report sections</div>
  <div class="nav-groups">
    {nav_html}
  </div>
</aside>

<main class="content">
<section id="overview" style="--acc:var(--acc-overview)">
  <div class="sec-head"><div class="sec-rule"></div><div>
    <p class="sec-kicker">Overview</p>
    <h2>How to read this report <span class="badge badge-derived">Method</span></h2>
  </div></div>
  <div class="qcard"><div class="q-label">Key interpretation</div>
    <div class="q-text">This report holds three annotation paths side by side, each count traceable to a canonical table, and states plainly what it does not reconcile.</div>
    <div class="q-why">Three annotation paths meet here and they do not agree with one another: the CAZyme gene-cluster table, the canonical CAZyme table, and the antimicrobial-peptide, resistance-gene and biosynthetic-cluster layer. A gene can appear in one and not another. Reading the numbers correctly means keeping those paths apart.</div>
    <div class="q-evidence">Every panel is computed from the canonical tables, and hovering any tile states its source file and calculation. Each section opens by naming the question it answers.</div>
  </div>
  <div id="companions">{companion_index_html(companions)}</div>  <div class="method">
    <div><b>Scope.</b> Carbohydrate-active enzyme repertoires by CAZy class and
      family, sulfatases, the gene clusters they sit in, and the
      antimicrobial-peptide, resistance-gene and biosynthetic-cluster context
      around them.</div>
    <div><b>Quality control is elsewhere.</b> Assembly and genome quality —
      QUAST, CheckM2, BUSCO, Kraken2, GTDB-Tk, the 16S ribosomal RNA and tRNA
      scans, metagenome-assembled genome recovery and the pass/fail gate — is
      aggregated in this run&apos;s <b>MultiQC report</b>. Nothing here repeats
      it, and no count in this report is filtered on it.</div>
    <div><b>Two CAZyme paths.</b> The gene-cluster table records dbCAN
      observations made in the cluster context, where <code>gene_type</code> is
      one primary call and is never counted. The canonical table is a separate
      multi-tool path. The two are <b>not reconciled here</b>, so a gene may
      appear in one and not the other.</div>
    <div><b>Sulfatases are found independently</b> of any CAZyme call, from the
      full annotation content. A gene typed CAZyme that also carries a
      sulfatase annotation is therefore counted in both, and the two totals are
      expected to overlap.</div>
    <div><b>Categories overlap by design.</b> A gene carrying several
      annotations is counted under each, so category columns deliberately do not
      sum to the gene total.</div>
    <div><b>Evidence tiers are stated, never blended.</b> <i>Consensus</i> keeps
      only assignments at least two tools agree on; <i>resolved</i> also admits
      single-tool calls. Every count in this report names the tier it used.</div>
  </div>

  <h3 class="subhead">The dataset in numbers</h3>
  <div class="kpi primary">
    <div title="Source: cazyme_table. Calculation: distinct genome_id (the bin). This is the CAZyme analysis universe; the MAG inventory lists every recovered bin, which may be larger."><b class="metric">{n_genomes}</b><span>Genomes</span><span class="kpi-help">analysis universe</span></div>
    <div title="Source: cazyme_table. Calculation: all rows, any tier, including unclassified. Evidence: one row is one family assignment for one gene, not one gene."><b class="metric">{n_observations}</b><span>CAZyme observations</span><span class="kpi-help">canonical rows</span></div>
    <div title="Source: cgc_gene_table. Calculation: distinct (genome_id, cgc_id) pairs."><b class="metric">{n_clusters}</b><span>Gene clusters</span><span class="kpi-help">clustered loci</span></div>
    <div title="Source: cgc_gene_table. Calculation: rows with is_sulfatase=True."><b class="metric">{n_sulf}</b><span>Sulfatases in gene clusters</span><span class="kpi-help">annotation-derived</span></div>
  </div>
  <div class="kpi-strip-label">Evidence and repertoire</div>
  <div class="kpi secondary">
    <div title="Source: cazyme_table. Calculation: consensus_call=True, n_tools≥2, unclassified=False. Evidence: two or more of DIAMOND, HMMER and dbCAN-sub agree on the family."><b>{n_consensus}</b><span>Consensus</span></div>
    <div title="Source: cazyme_table. Calculation: consensus + resolved-only. Evidence: every assigned family, including those resting on a single tool."><b>{n_resolved}</b><span>Resolved total</span></div>
    <div title="Source: cazyme_table. Calculation: unclassified_family=True. Evidence: no family could be assigned; in neither tier, and not silently dropped."><b>{n_excluded}</b><span>Unclassified</span></div>
    <div title="Source: cazyme_table. Calculation: distinct cazy_subfamily in the resolved tier. Evidence: official CAZy subfamilies retained, dbCAN-sub eCAMI clusters collapsed."><b>{n_families}</b><span>CAZy families</span></div>
  </div>
  <div class="kpi secondary">
    <div title="The six official CAZy classes: glycoside hydrolases, glycosyltransferases, carbohydrate esterases, polysaccharide lyases, auxiliary activities and carbohydrate-binding modules."><b>{n_classes}/6</b><span>Classes present</span></div>
    <div title="Source: cazyme_table. Calculation: resolved-tier rows with cazy_class=PL. Evidence: polysaccharide lyases are reported however rare, never collapsed into an other category."><b>{n_pl}</b><span>Polysaccharide lyases</span></div>
    <div title="Source: cazyme_table. Calculation: resolved minus consensus. Evidence: observations resting on exactly one tool — the difference the tier control exposes."><b>{n_single}</b><span>Resolved-only</span></div>
    <div title="Source: cazyme_table. Calculation: per-genome resolved/consensus totals, computed only where the consensus count is non-zero. Evidence: a genome with no consensus observation has no ratio, and is excluded rather than counted as zero."><b>{min_ratio}–{max_ratio}×</b><span>Expansion range</span></div>
  </div>
</section>

<section id="genomes" style="--acc:var(--acc-genomes)">
  <div class="sec-head"><div class="sec-rule"></div><div>
    <p class="sec-kicker">CAZyme</p>
    <h2>Genome summary <span class="badge badge-derived">Derived metric</span></h2>
  </div></div>
  <div class="qcard"><div class="q-label">Key interpretation</div>
    <div class="q-text">Each bin&apos;s carbohydrate-degradation machinery is counted under two evidence tiers, so the reader can see how much of the inventory rests on a single tool.</div>
    <div class="q-why">Consensus and resolved counts are the same observations under different evidence requirements; the ratio shows how much of the inventory rests on a single tool. Click a genome to filter the CGC Atlas below.</div>
    <div class="q-evidence">Source: cazyme_table.tsv (tier derivation) and cgc_gene_table.tsv (clusters, sulfatases), joined at genome level with the proteome columns.</div>
  </div>
  <div class="panel-actions">
    <button class="dl primary" onclick="exportTable('gsum','archeaflow_'+G.run_id+'_genome_summary.tsv')">Download TSV</button>
    <button class="dl primary" onclick="exportTableCSV('gsum','archeaflow_'+G.run_id+'_genome_summary.csv')">Download CSV</button>
  </div>
  <div class="tbl-wrap"><table class="tbl">
    <thead><tr><th>Genome</th><th class="num">CAZyme (consensus)</th><th class="num">CAZyme (resolved)</th>
      <th class="num" title="Resolved CAZyme observations divided by consensus CAZyme observations, times 100.">Resolved to consensus ratio (%)</th>
      <th class="num">Unclassified CAZyme observations</th>
      <th class="num">Gene clusters</th><th class="num">Sulfatases in gene clusters</th>{proteome_headers}</tr></thead>
    <tbody id="gsum"></tbody></table></div>
</section>

{mag_inventory_section}
{comparative_scope_note}

<section id="repertoire" style="--acc:var(--acc-cazyme)">
  <div class="sec-head"><div class="sec-rule"></div><div>
    <p class="sec-kicker">CAZyme</p>
    <h2>CAZyme repertoire <span class="badge badge-annotation">Annotation</span>
        <span class="badge badge-derived">Derived metric</span></h2>
  </div></div>
  <div class="qcard"><div class="q-label">Key interpretation</div>
    <div class="q-text">The repertoire&apos;s size and evenness differ by bin, and most of the consensus-to-resolved inflation is concentrated in glycoside hydrolases.</div>
    <div class="q-why">The difference between consensus and resolved evidence is the single most important caveat in the repertoire: most of the measured inflation is concentrated in glycoside hydrolases.</div>
    <div class="q-evidence">Source: cazyme_table.tsv. Consensus = two or more of DIAMOND, HMMER, dbCAN-sub agree; resolved adds every family resting on a single tool. In this dataset {n_single} of {n_total} observations rest on one tool.</div>
  </div>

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

  <h3 class="subhead">Tier effect by CAZy class</h3>
  <p class="note">Consensus keeps only assignments at least two tools agree on;
    resolved also admits single-tool calls. This shows, class by class, how many
    observations the looser tier adds. The bar is on one shared scale: solid is
    what consensus already supported, lighter is what resolved added.</p>
  <div class="panel-actions">
    <button class="dl primary" onclick="exportTierEffect('tsv')">Download TSV</button>
    <button class="dl primary" onclick="exportTierEffect('csv')">Download CSV</button>
  </div>
  <div class="tbl-wrap max-h-none"><table class="tbl tbl-fixed" id="tiereffect">
    <thead><tr><th>CAZy class</th>
      <th class="num">Consensus</th>
      <th class="num">Resolved</th>
      <th class="num">Added by resolved</th>
      <th data-visual="1">Growth</th>
      <th class="num">Lowest ratio</th>
      <th class="num">Highest ratio</th>
      <th>Highest ratio in</th></tr></thead>
    <tbody>{effect_table}</tbody></table></div>
  <p class="note" style="margin-top:6px">Counts are observations, and ratios
    are per genome, computed only where the consensus count is non-zero. A class
    absent from a genome contributes no ratio rather than a zero.</p>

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
    <div style="border-left:1px solid var(--border);padding-left:18px;margin-left:4px">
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
  <div class="panel-actions">
    <button class="dl primary" onclick="exportClassComposition()">Download TSV</button>
    <button class="dl primary" onclick="exportClassCompositionCSV()">Download CSV</button>
    <button class="dl" onclick="exportElementSVG('cbars','archeaflow_'+G.run_id+'_cazyme_class_'+tier)">Download SVG</button>
    <button class="dl" onclick="exportElementPNG('cbars','archeaflow_'+G.run_id+'_cazyme_class_'+tier)">Download PNG</button>
  </div>
  <div id="cbars"></div>
  <div class="caxis" id="caxis"></div>
  <div class="legend">{class_legend}</div>
</section>

<section id="families" style="--acc:var(--acc-cazyme)">
  <div class="sec-head"><div class="sec-rule"></div><div>
    <p class="sec-kicker">CAZyme</p>
    <h2>Family distribution <span class="badge badge-annotation">Annotation</span></h2>
  </div></div>
  <div class="qcard"><div class="q-label">Key interpretation</div>
    <div class="q-text">CAZy families, not just classes, show which substrates each bin&apos;s enzymatic inventory is pointed at.</div>
    <div class="q-why">Families are where a repertoire becomes testable biology: a genome&apos;s GH cells sum row-by-row to its GH bar above, but the families inside GH show which substrates the enzymatic inventory is really pointed at.</div>
    <div class="q-evidence">Genome × CAZy family at <code>cazy_subfamily</code> resolution — official CAZy subfamilies retained, dbCAN-sub eCAMI clusters collapsed. Follows the tier selected above. Cell values are observation counts, not genes.</div>
  </div>
  <p class="note">Cell values are <b>observation counts</b> and reconcile row by
    row with the class bars above: a genome's GH cells sum to its GH bar. The
    summary line below counts <b>distinct families</b>, which is a different
    quantity — 24 GH families can hold 23 GH observations in one genome and 16 in
    another.<br></p>
  <div class="controls">
    <label class="opt"><input type="radio" name="hmode" value="count" checked> Copy number</label>
    <label class="opt"><input type="radio" name="hmode" value="presence"> Presence</label>
    <span style="border-left:1px solid var(--line);padding-left:14px">
      Present in ≥ <input type="range" id="prev" min="1" max="{n_genomes}" value="1"
        style="vertical-align:middle;width:110px"> <b id="prevlab">1</b> genome(s)</span>
    <span class="note" style="margin:0" id="hcount"></span>
  </div>
  <div class="panel-actions">
    <button class="dl primary" onclick="exportTable('heat','archeaflow_'+G.run_id+'_family_matrix_'+tier+'.tsv')">Download TSV</button>
    <button class="dl primary" onclick="exportTableCSV('heat','archeaflow_'+G.run_id+'_family_matrix_'+tier+'.csv')">Download CSV</button>
    <button class="dl" onclick="exportElementSVG('heat','archeaflow_'+G.run_id+'_family_matrix_'+tier)">Download SVG</button>
    <button class="dl" onclick="exportElementPNG('heat','archeaflow_'+G.run_id+'_family_matrix_'+tier)">Download PNG</button>
  </div>
  <div class="tbl-wrap" aria-label="Genome by CAZy family heatmap"><div id="heat" style="padding:9px"></div></div>
</section>

{proteome_section}

<section id="sulfatase" style="--acc:var(--acc-sulfatase)">
  <div class="sec-head"><div class="sec-rule"></div><div>
    <p class="sec-kicker">Sulfatases</p>
    <h2>Sulfatase landscape <span class="badge badge-annotation">Annotation</span>
        <span class="badge badge-derived">Derived metric</span></h2>
  </div></div>
  <div class="qcard"><div class="q-label">Key interpretation</div>
    <div class="q-text">Sulfatases are enriched inside CAZyme clusters in specific subfamilies; the raw counts are shown alongside so single-digit ratios are not over-read.</div>
    <div class="q-why">A sulfatase inside a carbohydrate locus is a candidate for the cluster doing to sulfate esters what the CAZymes do to glycosidic bonds; one outside it is probably housekeeping. Enrichment tests that, with both raw counts shown so single-digit ratios are not over-read.</div>
    <div class="q-evidence">Source: sulfatase_table.tsv (SulfAtlas DIAMOND) joined to cgc_gene_table.tsv for cluster membership. Clustered = gene is a member of a CAZyme gene cluster; membership is never inferred from coordinates. No consensus/resolved tier exists for sulfatases.</div>
  </div>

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
  <div class="panel-actions">
    <button class="dl primary" onclick="exportSulDistribution()">Download TSV</button>
    <button class="dl primary" onclick="exportSulDistributionCSV()">Download CSV</button>
    <button class="dl" onclick="exportElementSVG('suldist','archeaflow_'+G.run_id+'_sulfatase_distribution')">Download SVG</button>
    <button class="dl" onclick="exportElementPNG('suldist','archeaflow_'+G.run_id+'_sulfatase_distribution')">Download PNG</button>
  </div>
  <div id="suldist"></div>

  <h3 class="subhead">Clustered sulfatases are not a random draw</h3>
  <p class="note">If cluster membership were incidental, subfamilies inside clusters
    would mirror those outside. Enrichment compares a subfamily's share of the
    clustered set with its share of the isolated set. <b>Both raw counts are shown
    beside every ratio</b>: at this sample size a ratio can rest on a handful of
    observations, and a multiplier quoted without its counts would claim more than
    the data supports.</p>
  <div class="panel-actions">
    <button class="dl primary" onclick="exportTable('sulenrich','archeaflow_'+G.run_id+'_sulfatase_enrichment.tsv')">Download TSV</button>
    <button class="dl primary" onclick="exportTableCSV('sulenrich','archeaflow_'+G.run_id+'_sulfatase_enrichment.csv')">Download CSV</button>
  </div>
  <div class="tbl-wrap max-h-sm"><table class="tbl">
    <thead><tr><th>Subfamily</th><th class="num">In clusters</th>
      <th class="num">Isolated</th><th class="num">Enrichment</th>
      <th>Counts behind the ratio</th>
      <th>CAZy families in the same clusters</th></tr></thead>
    <tbody id="sulenrich"></tbody></table></div>

  <h3 class="subhead">Subfamily repertoire per genome</h3>
  <p class="note">Genome × SulfAtlas subfamily, ordered by abundance. <code>S3</code> and
    <code>S4</code> appear at family level, where no subfamily was assigned.
    The final column counts <b>distinct subfamilies</b> — a count of labels,
    not a diversity index.</p>
  <div class="panel-actions">
    <button class="dl primary" onclick="exportTable('sulheat','archeaflow_'+G.run_id+'_sulfatase_matrix.tsv')">Download TSV</button>
    <button class="dl primary" onclick="exportTableCSV('sulheat','archeaflow_'+G.run_id+'_sulfatase_matrix.csv')">Download CSV</button>
    <button class="dl" onclick="exportElementSVG('sulheat','archeaflow_'+G.run_id+'_sulfatase_matrix')">Download SVG</button>
    <button class="dl" onclick="exportElementPNG('sulheat','archeaflow_'+G.run_id+'_sulfatase_matrix')">Download PNG</button>
  </div>
  <div class="tbl-wrap heat-surface"><div id="sulheat"></div></div>
  <div id="sulfam" style="margin-top:.6rem"></div>

  <h3 class="subhead">The clustered sulfatases and their loci</h3>
  <p class="note">Click a row to open its cluster in the genomic neighbourhood
    below, with the sulfatase gene highlighted.</p>
  <div class="panel-actions">
    <button class="dl primary" onclick="exportTable('sultbody','archeaflow_'+G.run_id+'_clustered_sulfatases.tsv')">Download TSV</button>
    <button class="dl primary" onclick="exportTableCSV('sultbody','archeaflow_'+G.run_id+'_clustered_sulfatases.csv')">Download CSV</button>
  </div>
  <div class="tbl-wrap max-h-lg"><table class="tbl">
    <thead><tr><th>Genome</th><th>Gene</th>
      <th>Subfamily</th><th>Cluster</th>
      <th class="num">Span (bp)</th><th class="num">Genes</th>
      <th>Composition</th><th>CAZy families present</th>
    </tr></thead><tbody id="sultbody"></tbody></table></div>

  <h3 class="subhead">Isolated sulfatases, observation by observation</h3>
  <p class="note">The sulfatases not inside any CAZyme cluster. E-value, target
    coverage and the matched database are shown for every one — being isolated
    describes the locus, not the quality of the hit.
    <b>Target coverage</b> is the percentage of the matched SulfAtlas protein
    covered by the alignment (<code>100 × (qend − qstart + 1) / target_length</code>,
    <code>sulfatase_table.coverage</code>) — a real DIAMOND alignment coverage in
    percent, not a base-pair length. Low coverage with a weak E-value marks a
    partial or marginal domain hit; the value is shown as observed and never
    rethresholded here.</p>
  <div class="panel-actions">
    <button class="dl primary" onclick="exportTable('sulfasolbody','archeaflow_'+G.run_id+'_isolated_sulfatases.tsv')">Download TSV</button>
    <button class="dl primary" onclick="exportTableCSV('sulfasolbody','archeaflow_'+G.run_id+'_isolated_sulfatases.csv')">Download CSV</button>
  </div>
  <div class="tbl-wrap max-h-lg fscan-wrap" style="overflow-x:auto"><table class="tbl">
    <thead><tr><th>Genome</th><th>Gene</th><th>Subfamily</th>
      <th>Subfamily assigned</th><th class="num">E-value</th>
      <th class="num">Target coverage (%)</th><th>Database</th><th>Source tool</th>
    </tr></thead><tbody id="sulfasolbody"></tbody></table></div>

  <div class="tierbox" style="margin-top:.9rem">
    <b>Scale caveat.</b> These figures come from {su_genomes} genomes. Enrichment
    ratios resting on single-digit counts are provisional and should be read as
    hypotheses for a larger dataset, not as results. The counts beside each ratio
    are there so a reader can judge that for themselves.
  </div>

  <div class="method" style="grid-template-columns:1fr;margin-top:.7rem">
    <div><b>Substrate interpretation is deferred.</b> Per-gene substrate analysis
      is not presented here because substrate coverage is incomplete in the
      current canonical annotation layer: {su_substrate}. An absent substrate
      assignment means <b>unknown</b>, not evidence that no substrate is acted
      upon, and the two are never conflated. Per-gene substrate values remain in
      <code>cazyme_table</code>. Genome-level substrate <i>counts</i> from
      dbCAN-sub are a separate, coarser view and are reported in the
      <a href="#substrate" style="color:var(--accent)">Substrate associations</a>
      section.</div>
  </div>
</section>

{funcscan_section}
{substrate_section}
{cgc_matrices_section}

<section id="atlas" style="--acc:var(--acc-cgc)">
  <div class="sec-head"><div class="sec-rule"></div><div>
    <p class="sec-kicker">CGC</p>
    <h2>CGC Atlas <span class="badge badge-context">Genomic context</span>
        <span class="badge badge-derived">Derived metric</span></h2>
  </div></div>
  <div class="qcard"><div class="q-label">Key interpretation</div>
    <div class="q-text">CAZymes cluster into operon-like loci, recorded here row by row with the full contents of each cluster.</div>
    <div class="q-why">Clustering is how a genome presses carbohydrate machinery into operon-like units. The atlas is the row-by-row record of that: click any row to draw the locus at true scale below.</div>
    <div class="q-evidence">Source: cgc_gene_table.tsv (dbCAN-CGC). Counting uses annotation-derived flags rather than dbCAN&apos;s single <code>gene_type</code> call, so categories overlap and the counts do not sum to the gene total.</div>
  </div>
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
      {"".join(f'<option value="{html.escape(g)}" title="{html.escape(g)}">{html.escape(mag_label(mag_labels, g))}</option>' for g in genomes)}</select>
    <button id="reset">Reset</button>
    <span class="note" style="margin:0" id="count"></span>
  </div>

  <div class="panel-actions">
    <button class="dl primary" onclick="exportTable('tbody','archeaflow_'+G.run_id+'_cgc_atlas.tsv')">Download TSV</button>
    <button class="dl primary" onclick="exportTableCSV('tbody','archeaflow_'+G.run_id+'_cgc_atlas.csv')">Download CSV</button>
  </div>
  <div class="tbl-wrap"><table class="tbl" aria-label="CGC Atlas">
    <thead><tr>
      <th data-k="genome_id">Genome</th>
      <th data-k="cgc_id">Cluster</th>
      <th data-k="contig_id">Contig</th>
      <th class="num" data-k="start">Start (bp)</th>
      <th class="num" data-k="end">End (bp)</th>
      <th class="num" data-k="span_bp">Span (bp)</th>
      <th class="num" data-k="n_genes">Genes</th>
      <th class="num" data-k="n_cazyme">CAZymes</th>
      <th class="num" data-k="n_transporter">Transporters</th>
      <th class="num" data-k="n_tf">Transcription factors</th>
      <th class="num" data-k="n_stp">Signal transduction proteins</th>
      <th class="num" data-k="n_sulfatase">Sulfatases</th>
      <th class="num" data-k="n_peptidase">Peptidases</th>
      <th class="num" data-k="n_untyped">No annotation</th></tr></thead><tbody id="tbody"></tbody>
  </table></div>
</section>

<section id="neighbourhood" style="--acc:var(--acc-cgc)">
  <div class="sec-head"><div class="sec-rule"></div><div>
    <p class="sec-kicker">CGC</p>
    <h2>Genomic neighbourhood <span class="badge badge-annotation">Annotation</span>
        <span class="badge badge-context">Genomic context</span></h2>
  </div></div>
  <div class="qcard"><div class="q-label">Key interpretation</div>
    <div class="q-text">Each cluster is drawn at true genomic scale, so gene order, orientation and spacing are shown as they are rather than normalised.</div>
    <div class="q-why">A constant pixels-per-kilobase means a 37 kb cluster is visibly longer than an 8 kb one, and gene order, orientation and spacing are drawn as they are — not normalised into artificial tightness.</div>
    <div class="q-evidence">Drawn at {PX_PER_KB} px/kb from cgc_gene_table. Arrows follow transcription; additional roles appear as dots above a gene; genes narrower than 6 px are drawn at that minimum and counted in the legend. Click any CGC row in the Atlas to change the locus.</div>
  </div>
  <p class="note">Drawn at a constant {PX_PER_KB} pixels per kilobase, so a cluster's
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
    <div class="panel-actions"><button class="dl" onclick="exportLocusSVG()">Download SVG</button><button class="dl" onclick="exportLocusPNG()">Download PNG</button></div>
  <div class="locus" id="locus"></div>
  </div>
</section>

{catalog_section}
</main>
</div>

<footer id="provenance" style="--acc:var(--acc-provenance)">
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
  {footer_catalog}
  {notes_html}
  <p style="margin-top:20px">Cluster membership and gene typing are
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
    parser.add_argument(
        "--esm2-results-dir", type=Path,
        help="Include the saved ESM-2 analysis for sample1 and Guerrero.",
    )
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
    proteome = load_proteome(canonical)
    proteome_check_note = None
    if proteome is None:
        print("# NOTE: proteome_table.tsv absent — proteome panel omitted",
              file=sys.stderr)
    else:
        # The proteome's protein count must match PROTEIN's, where that table
        # is present: two layers describing the same proteins that disagree on
        # how many there are is a discrepancy, not a rounding difference.
        protein_path = canonical / "protein_table.tsv"
        proteome_check_note = None
        if protein_path.is_file():
            counted = Counter(r["genome_id"] for r in read_tsv(protein_path))
            bad = [f"{g}: proteome {v['n_proteins']}, protein_table {counted[g]}"
                   for g, v in proteome["summary"].items()
                   if v["n_proteins"] is not None and counted[g] != v["n_proteins"]]
            if bad:
                raise SystemExit(
                    "ERROR: proteome_table and protein_table disagree on the "
                    "number of proteins.\n    " + "\n    ".join(bad) +
                    "\n  The report is not written.")
            proteome_check_note = ("reconciled; proteome_table == protein_table "
                                   "for every genome")
        print(f"# proteome: {len(proteome['genomes'])} genome(s), "
              f"pI method {proteome['pi_method'] or 'unstated'}", file=sys.stderr)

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

    # Layers rendered as their own sections. Each is optional: absence of a
    # layer means its section does not render (the producing stage was
    # skipped), not that the panel claims a value that does not exist.
    # The dataset and comparative layers are deliberately NOT loaded: QC now
    # lives in the MultiQC report and comparative metrics are out of scope, so
    # loading them would only cost time and invite their reintroduction.
    layers = {
        "funcscan": load_funcscan_layer(canonical),
        "substrate": load_substrate_layer(canonical),
        "cgc_matrices": load_cgc_matrices(canonical),
    }

    catalog_rows, unmapped = catalog_status(canonical)
    if unmapped:
        detail = "\n".join(f"    {u}" for u in unmapped[:20])
        more = f"\n    ... and {len(unmapped) - 20} more" if len(unmapped) > 20 else ""
        raise SystemExit(
            f"ERROR: {len(unmapped)} produced canonical file(s) have no mapping "
            f"in the report catalog.\n{detail}{more}\n"
            f"  Every table a canonical run produces must be drawn or explicitly\n"
            f"  catalogued. Add an entry to CATALOG_DEFS in build_cazyme_report.py\n"
            f"  — do not extend the catalog to silence the check.")
    present = sum(1 for r in catalog_rows if r["present"])
    print(f"# catalog: {present}/{len(catalog_rows)} canonical files mapped, "
          f"0 unmapped", file=sys.stderr)

    gate_rows = 0
    gate_path = canonical / "validation_passed.txt"
    if gate_path.is_file():
        gate_rows = sum(1 for ln in gate_path.read_text().splitlines()
                        if ln.strip() and not ln.lstrip().startswith("#"))

    # The integrity checks below run whether or not their findings are shown in
    # the document: the Validation panel is gone, so the build log is now the
    # only place these gates report. Removing a panel must never remove a gate.
    validation = {
        "gate": gate_path.is_file(),
        "gate_rows": gate_rows,
        "sulf_clustered": sulfatase["clustered"],
        "sulf_isolated": sulfatase["isolated"],
        "sulf_orphans": len(orphans),
        "internal": not bool(internal),
        "matrix_check": len(notes),
        "skipped": skipped,
        "proteome_check": proteome_check_note,
        "catalog": f"{present}/{len(catalog_rows)}",
        "catalog_unmapped": len(unmapped or []),
    }
    print(f"# gates: validation_passed.txt {'present' if validation['gate'] else 'ABSENT'}"
          f" ({gate_rows} rows) | sulfatase orphans {validation['sulf_orphans']}"
          f" | internal checks {'pass' if validation['internal'] else 'FAIL'}"
          f" | matrix cross-checks {validation['matrix_check']}"
          f" | catalog {validation['catalog']}"
          f" | proteome {proteome_check_note}", file=sys.stderr)
    output = Path(args.output)
    html = render(clusters, genes, cazyme, sulfatase, proteome, provenance, sources, notes,
               layers=layers, catalog_rows=catalog_rows, unmapped=unmapped,
               companions=companion_reports(canonical, Path(args.output)),
               mag_rows=load_mag_inventory(canonical),
               comparative_summary=load_comparative_summary(canonical))
    if args.esm2_results_dir:
        from build_esm2_report_section import ajouter_navigation, inserer, section_esm2

        html = ajouter_navigation(inserer(html, section_esm2(args.esm2_results_dir, output)))
    output.write_text(html, encoding="utf-8")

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
