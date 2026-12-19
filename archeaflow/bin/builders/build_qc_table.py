#!/usr/bin/env python3
"""
build_qc_table.py — builds the canonical QC table and applies the MIMAG gate.

Schema: docs/DATA_CONTRACTS.md "QC". Read that section's "Relationship
to merge_qc.py" note first — this builder is the target/corrected-path
implementation (calls bin/parsers/*.py directly instead of
re-implementing native-format parsing), but bin/merge_qc.py was NOT
changed or replaced in this pass; both currently exist.

Sources (all optional per-genome — a genome missing one tool's output
still gets a row, with NA in that tool's columns; §ARCHITECTURE.md "no
silently discarded genomes"):
  - CheckM2 quality_report.tsv     -> checkm2_completeness, checkm2_contamination
  - BUSCO short_summary*.txt       -> busco_*_percent
  - Kraken2 *.kraken2.report.txt   -> kraken2_top_taxon/rank/percent (see
    _kraken2_top_hit()'s docstring for the exact rank-search rule — this
    is real builder-layer summarization of a full tree, not a parser job,
    and got one iteration of that rule wrong — see the docstring and
    tests/bin/builders/test_build_qc_table.py before changing it again)
  - Barrnap *.barrnap.gff          -> barrnap_5s/16s/23s_present, barrnap_all_present
  - tRNAscan-SE *.trnascan.txt     -> trnascan_count (Pseudo-flagged
    entries excluded — see MIMAG's own definition of the tRNA count)

MIMAG gate: assets/qc_thresholds.yml, mirrored here (not
re-implemented against bin/merge_qc.py's copy of the same logic —
see the docstring in that section of docs/DATA_CONTRACTS.md).

Usage:
    python build_qc_table.py \\
        --checkm2-dir ... --busco-dir ... --kraken2-dir ... \\
        --barrnap-dir ... --trnascan-dir ... \\
        --thresholds assets/qc_thresholds.yml \\
        --output qc_table.tsv
"""

import argparse
import glob
import os
import sys
from typing import Dict, Optional

import pandas as pd
import yaml
from builder_common import import_parser, iter_sample_files, load_id_manifest, write_canonical

checkm2 = import_parser("checkm2")
busco = import_parser("busco")
kraken2 = import_parser("kraken2")
barrnap = import_parser("barrnap")
trnascan = import_parser("trnascan")

PROKARYOTE_RRNA_TYPES = {"5S_rRNA", "16S_rRNA", "23S_rRNA"}

OUTPUT_COLUMNS = [
    "genome_id", "sample_id", "mimag_quality", "pass",
    "checkm2_completeness", "checkm2_contamination",
    "busco_complete_percent", "busco_single_percent", "busco_duplicated_percent",
    "busco_fragmented_percent", "busco_missing_percent",
    "kraken2_top_taxon", "kraken2_top_rank", "kraken2_top_percent",
    "barrnap_5s_present", "barrnap_16s_present", "barrnap_23s_present", "barrnap_all_present",
    "trnascan_count",
]


def _kraken2_top_hit(report_path: str, sample_id: str):
    """
    Pick a single "top hit" out of Kraken2's full classification tree
    for QC display — this is exactly the kind of summarization
    bin/parsers/common.py rule H reserves for builders, not parsers
    (bin/parsers/kraken2.py preserves the whole tree deliberately).

    Rule (documented here because it's a real judgment call, not an
    obvious one, and got one iteration wrong — see
    tests/bin/builders/test_build_qc_table.py's fallback test): search
    rank levels from most to least specific (species down to domain —
    S, G, F, O, C, P, K, D) and return the highest percent_covered row
    at the FIRST level that has any rows at all. Root ('R') and
    unclassified ('U') are never returned — they're near-universal for
    any correctly-classified sample and would drown out a real, more
    specific hit (an earlier version only excluded U/R and let 'D'
    fall through, which does exactly that — a 70%-genus hit lost to a
    100%-domain row that says nothing about contamination). Returns
    (NA, NA, NA) if the tree has no rows at any of these ranks.
    """
    result = kraken2.parse(report_path, sample_id=sample_id)
    df = result.data
    if df.empty:
        return pd.NA, pd.NA, pd.NA

    for rank in ("S", "G", "F", "O", "C", "P", "K", "D"):
        at_rank = df[df["rank_code"] == rank]
        if not at_rank.empty:
            row = at_rank.loc[at_rank["percent_covered"].idxmax()]
            return row["name"], row["rank_code"], row["percent_covered"]
    return pd.NA, pd.NA, pd.NA


def _barrnap_presence(gff_path: str, sample_id: str):
    result = barrnap.parse(gff_path, sample_id=sample_id)
    types_found = set(result.data["rrna_type"]) if not result.data.empty else set()
    has_5s = "5S_rRNA" in types_found
    has_16s = "16S_rRNA" in types_found
    has_23s = "23S_rRNA" in types_found
    return has_5s, has_16s, has_23s, (has_5s and has_16s and has_23s)


def _trnascan_count(path: str, sample_id: str) -> int:
    result = trnascan.parse(path, sample_id=sample_id)
    df = result.data
    if df.empty:
        return 0
    is_pseudo = df["isotype"].astype(str).str.lower() == "pseudo"
    return int((~is_pseudo).sum())


DEFAULT_PASS_BANDS = ("high_quality", "medium_quality")


def gate_pass_bands(thresholds):
    """Return the MIMAG bands allowed past the QC gate (assets/qc_thresholds.yml
    -> gate.pass_bands).

    B5: `pass` is a policy decision, not a derivation. It used to be
    computed as "not fail and not unclassified", which silently admitted
    low_quality genomes — including a 0%-complete one — into functional
    annotation and comparative genomics under hard_gate. The band and the
    gate verdict are now separate concerns: `mimag_quality` is unchanged,
    and this reads the explicit policy.

    An unknown band name is an error, not a shrug: a typo like
    `medium-quality` would otherwise silently exclude every genome.
    """
    known = {"high_quality", "medium_quality", "low_quality"}
    bands = (thresholds or {}).get("gate", {}).get("pass_bands")
    if bands is None:
        return set(DEFAULT_PASS_BANDS)
    if isinstance(bands, str) or not hasattr(bands, "__iter__"):
        raise ValueError(
            f"qc_thresholds.yml: gate.pass_bands must be a list, got {bands!r}"
        )
    bands = set(bands)
    unknown = sorted(bands - known)
    if unknown:
        raise ValueError(
            f"qc_thresholds.yml: gate.pass_bands contains unknown band(s) "
            f"{unknown}. Valid bands: {sorted(known)}."
        )
    return bands


def classify_mimag(completeness, contamination, rrna_all_present, trna_count, thresholds) -> str:
    """
    Apply assets/qc_thresholds.yml's mimag block. Missing rRNA/tRNA
    evidence is treated as "high-quality requirement not confirmed" —
    never assumed met — so a genome with no Barrnap/tRNAscan-SE
    result can still land in medium/low_quality, just not high_quality.
    """
    if pd.isna(completeness) or pd.isna(contamination):
        return "unclassified"

    hq = thresholds["mimag"]["high_quality"]
    mq = thresholds["mimag"]["medium_quality"]
    lq = thresholds["mimag"]["low_quality"]

    rrna_ok = (not hq.get("require_rrna")) or (rrna_all_present is True)
    trna_ok = (not hq.get("min_trna")) or (pd.notna(trna_count) and trna_count >= hq["min_trna"])

    if (completeness >= hq["min_completeness"] and contamination <= hq["max_contamination"]
            and rrna_ok and trna_ok):
        return "high_quality"
    if completeness >= mq["min_completeness"] and contamination <= mq["max_contamination"]:
        return "medium_quality"
    if contamination <= lq["max_contamination"]:
        return "low_quality"
    return "fail"


def build(checkm2_dir: str, busco_dir: str, kraken2_dir: str,
          barrnap_dir: str, trnascan_dir: str, thresholds: dict,
          id_manifest: Optional[Dict[str, str]] = None) -> pd.DataFrame:
    # B5: explicit gate policy, read once. See gate_pass_bands().
    _pass_bands = gate_pass_bands(thresholds)

    checkm2_files = iter_sample_files(checkm2_dir, "*/quality_report.tsv", id_manifest=id_manifest)
    busco_files = {}
    for p in sorted(glob.glob(os.path.join(busco_dir, "*", "short_summary*.txt"))):
        staged = os.path.basename(os.path.dirname(p))
        if id_manifest is None:
            busco_files[staged] = p
        elif staged in id_manifest:
            busco_files[id_manifest[staged]] = p
        else:
            raise ValueError(
                f"Staged BUSCO directory {staged!r} is not listed in the genome-id "
                f"manifest. Refusing to guess its genome_id. Known: {sorted(id_manifest)}"
            )
    kraken2_files = iter_sample_files(kraken2_dir, "*.kraken2.report.txt", [".kraken2.report.txt"], id_manifest=id_manifest)
    barrnap_files = iter_sample_files(barrnap_dir, "*.barrnap.gff", [".barrnap.gff"], id_manifest=id_manifest)
    trnascan_files = iter_sample_files(trnascan_dir, "*.trnascan.txt", [".trnascan.txt"], id_manifest=id_manifest)

    all_samples = sorted(
        set(checkm2_files) | set(busco_files) | set(kraken2_files)
        | set(barrnap_files) | set(trnascan_files)
    )
    if not all_samples:
        raise ValueError("No samples found under any of the provided tool directories.")

    rows = []
    for sample_id in all_samples:
        row = {"genome_id": sample_id, "sample_id": sample_id}

        if sample_id in checkm2_files:
            d = checkm2.parse(checkm2_files[sample_id], sample_id=sample_id).data
            if not d.empty:
                row["checkm2_completeness"] = d.iloc[0].get("completeness")
                row["checkm2_contamination"] = d.iloc[0].get("contamination")

        if sample_id in busco_files:
            d = busco.parse(busco_files[sample_id], sample_id=sample_id).data
            if not d.empty:
                b = d.iloc[0]
                row["busco_complete_percent"] = b.get("complete_percent")
                row["busco_single_percent"] = b.get("single_percent")
                row["busco_duplicated_percent"] = b.get("duplicated_percent")
                row["busco_fragmented_percent"] = b.get("fragmented_percent")
                row["busco_missing_percent"] = b.get("missing_percent")

        if sample_id in kraken2_files:
            taxon, rank, pct = _kraken2_top_hit(kraken2_files[sample_id], sample_id)
            row["kraken2_top_taxon"], row["kraken2_top_rank"], row["kraken2_top_percent"] = taxon, rank, pct

        if sample_id in barrnap_files:
            s5, s16, s23, all_present = _barrnap_presence(barrnap_files[sample_id], sample_id)
            row["barrnap_5s_present"] = s5
            row["barrnap_16s_present"] = s16
            row["barrnap_23s_present"] = s23
            row["barrnap_all_present"] = all_present

        if sample_id in trnascan_files:
            row["trnascan_count"] = _trnascan_count(trnascan_files[sample_id], sample_id)

        row["mimag_quality"] = classify_mimag(
            row.get("checkm2_completeness", pd.NA),
            row.get("checkm2_contamination", pd.NA),
            row.get("barrnap_all_present", pd.NA),
            row.get("trnascan_count", pd.NA),
            thresholds,
        )
        row["pass"] = row["mimag_quality"] in _pass_bands

        rows.append(row)

    df = pd.DataFrame(rows)
    for col in OUTPUT_COLUMNS:
        if col not in df.columns:
            df[col] = pd.NA
    return df[OUTPUT_COLUMNS]


def main():
    ap = argparse.ArgumentParser(description="Build the canonical QC table and apply the MIMAG gate.")
    ap.add_argument("--checkm2-dir", required=True)
    ap.add_argument("--busco-dir", required=True)
    ap.add_argument("--kraken2-dir", required=True)
    ap.add_argument("--barrnap-dir", required=True)
    ap.add_argument("--trnascan-dir", required=True)
    ap.add_argument("--thresholds", required=True, help="Path to qc_thresholds.yml")
    ap.add_argument("--id-manifest", default=None,
                    help="TSV of genome_id<TAB>staged_filename, written by the "
                         "Nextflow layer from each channel's meta map. When given, "
                         "genome identity comes from meta, never from a filename.")
    ap.add_argument("--output", "-o", default=None)
    args = ap.parse_args()

    with open(args.thresholds) as fh:
        thresholds = yaml.safe_load(fh)

    df = build(args.checkm2_dir, args.busco_dir, args.kraken2_dir,
               args.barrnap_dir, args.trnascan_dir, thresholds,

                   id_manifest=(load_id_manifest(args.id_manifest) if args.id_manifest else None))

    if args.output:
        write_canonical(df, args.output, sort_by=["genome_id"])
    else:
        df.sort_values("genome_id").to_csv(sys.stdout, sep="\t", index=False)


if __name__ == "__main__":
    main()
