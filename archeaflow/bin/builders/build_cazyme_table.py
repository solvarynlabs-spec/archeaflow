#!/usr/bin/env python3
"""
build_cazyme_table.py — builds the canonical CAZYME table from all three
dbCAN annotation tools.

Schema: docs/DATA_CONTRACTS.md "CAZYME".

Sources (all read from the same per-genome dbCAN output directory)
------------------------------------------------------------------
    diamond.out                 -> DIAMOND homology hits, E-value, bit score, EC
    dbCAN_hmm_results.tsv       -> HMMER domain hits, i-Evalue, coverage
    dbCANsub_hmm_results.tsv    -> eCAMI subfamily, substrate, domain coordinates

`overview.tsv` is deliberately NOT a source. dbCAN documents it as a summary,
and using it costs three things this builder recovers:

1. **Rows.** overview.tsv leaves "Recommend Results" as "-" when dbCAN does not
   consider a gene a CAZyme, and the previous parser dropped those rows. That
   discarded 194 of 413 observations in the reference run — 39-56% per genome,
   and disproportionately from the GH-poorest genomes, which biases against
   exactly the divergent enzymes this project studies.
2. **Statistics.** E-value, bit score, percent identity, coverage and alignment
   coordinates exist only in the per-tool files.
3. **Conflicting calls.** See `family_conflict` below.

Evidence tiers, and how they differ from dbCAN's
------------------------------------------------
dbCAN defines a CAZyme as one "predicted by at least 2 tools". Verified against
the reference run, that count is **per gene**, not per family: a gene where
HMMER says GH179 and dbCAN-sub says GH109 is reported by dbCAN as a two-tool
GH109 call, and the GH179 evidence is discarded.

This builder counts **per (gene, family)**, which is the stricter and more
honest measure. Validated on two genomes independently:

    sample5: ours 52, dbCAN 56, ours-not-dbCAN 0
    sample4: ours 30, dbCAN 32, ours-not-dbCAN 0

Zero false positives in both. Every difference is a case where dbCAN's
gene-level tally credits a single-tool family call with two-tool support.

`n_tools` here is therefore NOT dbCAN's `#ofTools` and must not be reconciled
with it. See docs/DATA_CONTRACTS.md, C-UNIV.

Family matching
---------------
Tools report different levels of specificity for the same domain: HMMER emits
GT81, dbCAN-sub emits GT81_e16, DIAMOND emits GT81. They are unioned on the
BASE family (class + number, subfamily stripped), because that is the level at
which the tools are making the same claim. The subfamily is retained as an
attribute, sourced from dbCAN-sub, which is the only tool that assigns one.

Usage:
    python build_cazyme_table.py --dbcan-dir path/to/staged/dbcan --output cazyme_table.tsv
"""

import argparse
import re
import sys

from collections import defaultdict
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import pandas as pd
from builder_common import find_dbcan_overviews, import_parser, load_id_manifest, write_canonical

dbcan_diamond = import_parser("dbcan_diamond")
dbcan_hmm = import_parser("dbcan_hmm")
dbcan_sub = import_parser("dbcan_sub")

# Splits a family token into its base family and optional subfamily.
#   "GT81"      -> ("GT81", "")
#   "GT81_e16"  -> ("GT81", "e16")     eCAMI cluster from dbCAN-sub
#   "GH13_49"   -> ("GH13", "49")      official CAZy subfamily
FAMILY_RE = re.compile(r"^(?P<base>[A-Za-z]{2,4}\d+)(?:_(?P<subfamily>e?\d+))?$")

# An eCAMI cluster suffix, as distinct from an official CAZy subfamily.
#
#   GH13_49    official CAZy subfamily. Curated, stable across releases,
#              and defined precisely BECAUSE family level is functionally
#              ambiguous - GH13 spans alpha-amylase, pullulanase and
#              cyclodextrin glucanotransferase. KEPT.
#   GT4_e2133  dbCAN-sub eCAMI cluster. Not curated, not stable across
#              dbCAN releases, and a cluster in one genome has no
#              guaranteed correspondence to one in another. STRIPPED.
#
# Matches bin/parsers/dbcan_cgc.py, so the CAZyme and CGC layers describe
# the same enzymes at the same resolution.
ECAMI_SUFFIX_RE = re.compile(r"_e\d+$")

# CAZy maintains a small number of unclassified families (GT0 is the documented
# example). A hit to one is a real hit, but the family carries no specific
# identity, so it must not be counted alongside resolved families in
# composition analyses.
UNCLASSIFIED_RE = re.compile(r"^[A-Za-z]{2,4}0$")

TOOL_DIAMOND = "DIAMOND"
TOOL_HMM = "dbCAN_hmm"
TOOL_SUB = "dbCAN_sub"

SOURCE_FILES = {
    # Native filenames are owned by the parsers that understand each format
    # (AF-3). A dbCAN rename is fixed in the parser, not here.
    TOOL_DIAMOND: dbcan_diamond.NATIVE_FILENAME,
    TOOL_HMM: dbcan_hmm.NATIVE_FILENAME,
    TOOL_SUB: dbcan_sub.NATIVE_FILENAME,
}

OUTPUT_COLUMNS = [
    "genome_id", "sample_id", "gene_id",
    "cazyme_family", "raw_cazyme_hit", "cazy_subfamily", "base_family",
    "cazy_class", "family", "subfamily",
    "unclassified_family",
    "n_tools", "evidence_tools", "family_source", "consensus_call",
    "family_conflict",
    "domain_start", "domain_end",
    "substrate", "substrate_evidence",
    "ec_number", "evalue", "bit_score", "percent_identity", "hmm_coverage",
    "source_tool", "parser", "parser_version",
]


def split_family(token: str) -> Tuple[Optional[str], Optional[str]]:
    """
    Split a family token into (base_family, subfamily).

    Returns (None, None) for a token that does not match the expected shape.
    The caller decides whether that is an error; this function does not guess.
    """
    if not isinstance(token, str) or not token.strip():
        return None, None
    match = FAMILY_RE.match(token.strip())
    if not match:
        return None, None
    return match.group("base"), (match.group("subfamily") or "")


def to_cazy_subfamily(token: str) -> str:
    """
    The canonical storage level: official CAZy subfamily kept, eCAMI stripped.

        "GH13_49"   -> "GH13_49"
        "GT4_e2133" -> "GT4"
        "GT2"       -> "GT2"

    Subfamily aggregates to family; family cannot recover subfamily. So the
    canonical table stores the finest scientifically valid resolution and the
    matrix builder derives coarser levels from it, asserting C-AGG.
    """
    return ECAMI_SUFFIX_RE.sub("", token.strip())


def split_base(base_family: str) -> Tuple[str, str]:
    """Split a base family such as "GH13" into ("GH", "13")."""
    match = re.match(r"^([A-Za-z]+)(\d+)$", base_family)
    if not match:
        return "", ""
    return match.group(1), match.group(2)


def read_tool_observations(genome_dir: Path, sample_id: str):
    """
    Read all three per-tool files for one genome.

    Returns (observations, warnings, tools_present) where `observations` maps
    (gene_id, base_family) to a dict of per-tool evidence.

    A missing file means the tool did not run for this genome. That is recorded
    in `tools_present` and is NOT the same as the tool running and finding
    nothing — per docs/ARCHITECTURE.md AF-6, absence is not zero.
    """
    observations: Dict[Tuple[str, str], dict] = defaultdict(
        lambda: {"tools": {}, "subfamily": "", "raw": {}}
    )
    warnings: List[str] = []
    tools_present: List[str] = []

    for tool, filename in SOURCE_FILES.items():
        path = genome_dir / filename
        if not path.exists():
            warnings.append(
                f"{sample_id}: {filename} absent; {tool} evidence unavailable "
                f"(not zero) for this genome."
            )
            continue

        tools_present.append(tool)

        if tool == TOOL_DIAMOND:
            result = dbcan_diamond.parse(str(path), sample_id=sample_id)
        elif tool == TOOL_HMM:
            result = dbcan_hmm.parse(str(path), sample_id=sample_id)
        else:
            result = dbcan_sub.parse(str(path), sample_id=sample_id)

        for row in result.data.to_dict("records"):
            base, subfamily = split_family(str(row.get("cazyme_family", "")))
            if base is None:
                # The parsers already raise on unrecognised tokens; reaching
                # here would mean a parser emitted something it should not.
                raise ValueError(
                    f"{sample_id}: {filename} produced family token "
                    f"{row.get('cazyme_family')!r}, which this builder cannot "
                    f"split. Parser and builder have diverged."
                )

            entry = observations[(str(row["gene_id"]), base)]
            entry["tools"][tool] = row
            if subfamily and not entry["subfamily"]:
                entry["subfamily"] = subfamily

    return observations, warnings, tools_present


def find_family_conflicts(observations) -> set:
    """
    Genes where the tools name entirely disjoint families.

    Verified in the reference run: HMMER reports GH179 while dbCAN-sub reports
    GH109, on four genes across two genomes. dbCAN's own output keeps only the
    dbCAN-sub call. Both are retained here and flagged, because a disagreement
    between annotation methods is a finding, not noise to be resolved silently.
    """
    families_by_gene = defaultdict(lambda: defaultdict(set))
    for (gene_id, base), entry in observations.items():
        for tool in entry["tools"]:
            families_by_gene[gene_id][tool].add(base)

    conflicted = set()
    for gene_id, by_tool in families_by_gene.items():
        if len(by_tool) < 2:
            continue
        if not set.intersection(*by_tool.values()):
            conflicted.add(gene_id)
    return conflicted


def build_records(observations, conflicted, sample_id, tools_present):
    """Turn per-tool evidence into canonical rows, one per (gene, base family)."""
    records = []

    for (gene_id, base_family), entry in sorted(observations.items()):
        tools = entry["tools"]
        tool_names = sorted(tools)

        # Precedence for the reported token, matching dbCAN's documented
        # CAZy-sub > dbCAN-sub > dbCAN-fam ordering: the most specific
        # available call wins.
        subfamily = entry["subfamily"]
        cazyme_family = f"{base_family}_{subfamily}" if subfamily else base_family

        if TOOL_SUB in tools:
            family_source = TOOL_SUB
        elif TOOL_HMM in tools:
            family_source = TOOL_HMM
        else:
            family_source = TOOL_DIAMOND

        diamond_row = tools.get(TOOL_DIAMOND, {})
        hmm_row = tools.get(TOOL_HMM, {})
        sub_row = tools.get(TOOL_SUB, {})

        # Domain coordinates: prefer dbCAN-sub, then HMMER. Both are HMM-based
        # and report positions on the query protein. DIAMOND's coordinates
        # describe an alignment, not a domain, so they are kept separately.
        domain_start = sub_row.get("domain_start") or hmm_row.get("domain_start") or ""
        domain_end = sub_row.get("domain_end") or hmm_row.get("domain_end") or ""

        substrate = sub_row.get("substrate", "") if sub_row else ""
        if TOOL_SUB not in tools:
            substrate_evidence = "not_in_dbcan_sub"
        elif substrate:
            substrate_evidence = "dbcan_sub"
        else:
            substrate_evidence = "dbcan_sub_no_substrate"

        cazy_class, family_number = split_base(base_family)

        records.append({
            "genome_id": sample_id,
            "sample_id": sample_id,
            "gene_id": gene_id,
            "cazyme_family": cazyme_family,
            # The source tool's own uncleaned token, kept for traceability so
            # any row can be traced back to the exact text a tool wrote.
            "raw_cazyme_hit": tools[family_source].get("raw_cazyme_hit", ""),
            "cazy_subfamily": to_cazy_subfamily(cazyme_family),
            "base_family": base_family,
            "cazy_class": cazy_class,
            "family": family_number,
            "subfamily": subfamily,
            "unclassified_family": bool(UNCLASSIFIED_RE.match(base_family)),
            "n_tools": len(tools),
            "evidence_tools": ";".join(tool_names),
            "family_source": family_source,
            "consensus_call": len(tools) >= 2,
            "family_conflict": gene_id in conflicted,
            "domain_start": domain_start,
            "domain_end": domain_end,
            "substrate": substrate,
            "substrate_evidence": substrate_evidence,
            "ec_number": diamond_row.get("ec_number", ""),
            "evalue": diamond_row.get("evalue", ""),
            "bit_score": diamond_row.get("bit_score", ""),
            "percent_identity": diamond_row.get("percent_identity", ""),
            "hmm_coverage": hmm_row.get("coverage", ""),
            "source_tool": "dbCAN",
            "parser": "dbcan_diamond;dbcan_hmm;dbcan_sub",
            "parser_version": ";".join([
                dbcan_diamond.__version__, dbcan_hmm.__version__, dbcan_sub.__version__,
            ]),
        })

    return records


def build(dbcan_dir: str,
          id_manifest: Optional[Dict[str, str]] = None) -> pd.DataFrame:
    """Build the canonical CAZYME table across every genome under `dbcan_dir`."""
    overviews = find_dbcan_overviews(dbcan_dir, id_manifest=id_manifest)
    if not overviews:
        raise ValueError(f"No dbCAN genome directories found under {dbcan_dir!r}")

    frames = []
    for sample_id, overview_path in overviews.items():
        genome_dir = Path(overview_path).parent

        observations, warnings, tools_present = read_tool_observations(genome_dir, sample_id)
        for warning in warnings:
            print(f"# WARNING: {warning}", file=sys.stderr)

        if not tools_present:
            raise ValueError(
                f"{sample_id}: none of {list(SOURCE_FILES.values())} were found. "
                f"dbCAN did not produce usable output for this genome."
            )

        if not observations:
            print(f"# NOTE: {sample_id}: no CAZyme observations from any tool.",
                  file=sys.stderr)
            continue

        conflicted = find_family_conflicts(observations)
        records = build_records(observations, conflicted, sample_id, tools_present)
        frames.append(pd.DataFrame(records, columns=OUTPUT_COLUMNS))

    if not frames:
        raise ValueError("No CAZyme observations in any genome — nothing to build.")

    return pd.concat(frames, ignore_index=True)[OUTPUT_COLUMNS]


def main():
    ap = argparse.ArgumentParser(description="Build the canonical CAZYME table.")
    ap.add_argument("--dbcan-dir", required=True,
                    help="Directory containing per-genome dbCAN result directories.")
    ap.add_argument("--id-manifest", default=None,
                    help="TSV of genome_id<TAB>staged_filename, written by the "
                         "Nextflow layer from each channel's meta map. When given, "
                         "genome identity comes from meta, never from a filename.")
    ap.add_argument("--output", "-o", default=None)
    args = ap.parse_args()

    df = build(args.dbcan_dir,
               id_manifest=(load_id_manifest(args.id_manifest) if args.id_manifest else None))

    sort_by = ["sample_id", "gene_id", "base_family"]
    if args.output:
        write_canonical(df, args.output, sort_by=sort_by)
    else:
        df.sort_values(sort_by).to_csv(sys.stdout, sep="\t", index=False)


if __name__ == "__main__":
    main()
