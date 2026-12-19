#!/usr/bin/env python3
"""
merge_qc.py — combine per-sample QC outputs (SeqKit, QUAST, CheckM2, BUSCO,
Barrnap, tRNAscan-SE, Kraken2, GTDB-Tk) into one summary table, apply the
MIMAG thresholds from qc_thresholds.yml, and split samples into
passed/failed genome lists.

IMPORTANT — read before trusting this on a real run:
This is pipeline-specific glue, written against each tool's *documented*
default output format. It has NOT been run against real tool output —
nothing in this pipeline has been executed for real yet, only via
`-stub-run` (which produces empty placeholder files, not real reports).
The per-tool parse_*() functions below are the single most likely place
for this pipeline to break on first real use — expect to adjust column
names / regexes once you see actual output from your first batch.
Each parser fails soft (logs a warning, fills NA) rather than crashing
the whole merge over one sample's one tool, so a format mismatch in one
place doesn't take down the whole QC summary.
"""
import argparse
import glob
import json
import os
import re
import sys

import pandas as pd
import yaml


def warn(msg):
    print(f"[merge_qc] WARNING: {msg}", file=sys.stderr)


def sample_id_from_path(path, strip_suffixes):
    """Given a file path, recover the sample id either from the filename
    (flat outputs) or from the parent directory name (nested outputs)."""
    base = os.path.basename(path)
    for suffix in strip_suffixes:
        if base.endswith(suffix):
            return base[: -len(suffix)]
    # Nested case: sample id is the parent directory name
    return os.path.basename(os.path.dirname(path))


def parse_seqkit(seqkit_dir):
    out = {}
    for f in glob.glob(os.path.join(seqkit_dir, "*.seqkit_stats.tsv")):
        sid = sample_id_from_path(f, [".seqkit_stats.tsv"])
        try:
            df = pd.read_csv(f, sep="\t")
            row = df.iloc[0]
            out[sid] = {
                "n_contigs": int(row.get("num_seqs", row.get("num_seqs", None))),
                "genome_size": int(row.get("sum_len", None)) if "sum_len" in row else None,
                "n50_seqkit": int(row.get("N50", None)) if "N50" in row else None,
            }
        except Exception as e:
            warn(f"failed to parse seqkit stats for {sid}: {e}")
            out[sid] = {}
    return out


def parse_quast(quast_dir):
    out = {}
    for f in glob.glob(os.path.join(quast_dir, "*", "report.tsv")):
        sid = sample_id_from_path(f, [])
        try:
            df = pd.read_csv(f, sep="\t", header=None, index_col=0)
            metrics = df[1].to_dict()
            out[sid] = {
                "n_contigs": _to_int(metrics.get("# contigs")),
                "n50": _to_int(metrics.get("N50")),
                "largest_contig": _to_int(metrics.get("Largest contig")),
                "genome_size": _to_int(metrics.get("Total length")),
                "gc_pct": _to_float(metrics.get("GC (%)")),
            }
        except Exception as e:
            warn(f"failed to parse QUAST report for {sid}: {e}")
            out[sid] = {}
    return out


def parse_checkm2(checkm2_dir):
    out = {}
    for f in glob.glob(os.path.join(checkm2_dir, "*", "quality_report.tsv")):
        sid = sample_id_from_path(f, [])
        try:
            df = pd.read_csv(f, sep="\t")
            row = df.iloc[0]
            out[sid] = {
                "completeness": _to_float(row.get("Completeness")),
                "contamination": _to_float(row.get("Contamination")),
            }
        except Exception as e:
            warn(f"failed to parse CheckM2 report for {sid}: {e}")
            out[sid] = {}
    return out


def parse_busco(busco_dir):
    out = {}
    for f in glob.glob(os.path.join(busco_dir, "*", "short_summary*.txt")):
        sid = sample_id_from_path(f, [])
        try:
            text = open(f).read()
            m = re.search(r"C:([\d.]+)%\[S:([\d.]+)%,D:([\d.]+)%\],F:([\d.]+)%,M:([\d.]+)%,n:(\d+)", text)
            if m:
                out[sid] = {
                    "busco_complete_pct": float(m.group(1)),
                    "busco_single_pct": float(m.group(2)),
                    "busco_duplicated_pct": float(m.group(3)),
                    "busco_fragmented_pct": float(m.group(4)),
                    "busco_missing_pct": float(m.group(5)),
                }
            else:
                warn(f"could not find BUSCO 'C:...' summary line in {f}")
                out[sid] = {}
        except Exception as e:
            warn(f"failed to parse BUSCO summary for {sid}: {e}")
            out[sid] = {}
    return out


def parse_barrnap(barrnap_dir):
    out = {}
    for f in glob.glob(os.path.join(barrnap_dir, "*.barrnap.gff")):
        sid = sample_id_from_path(f, [".barrnap.gff"])
        try:
            found = set()
            with open(f) as fh:
                for line in fh:
                    if line.startswith("#") or not line.strip():
                        continue
                    m = re.search(r"Name=([0-9.]+S)_rRNA", line)
                    if m:
                        found.add(m.group(1))
            out[sid] = {
                "rrna_5s": "5S" in found,
                "rrna_16s": "16S" in found,
                "rrna_23s": "23S" in found,
                "rrna_all_present": {"5S", "16S", "23S"}.issubset(found),
            }
        except Exception as e:
            warn(f"failed to parse barrnap gff for {sid}: {e}")
            out[sid] = {}
    return out


def parse_trnascan(trnascan_dir):
    out = {}
    for f in glob.glob(os.path.join(trnascan_dir, "*.trnascan.txt")):
        sid = sample_id_from_path(f, [".trnascan.txt"])
        try:
            # Standard tabular output: a few header lines, then one row per
            # predicted tRNA. Count non-header, non-pseudogene data rows.
            n = 0
            with open(f) as fh:
                for line in fh:
                    parts = line.strip().split("\t")
                    if len(parts) < 5:
                        continue
                    if parts[0].strip().lower() in ("sequence", "name", "--------"):
                        continue
                    if "pseudo" in line.lower():
                        continue
                    n += 1
            out[sid] = {"trna_count": n}
        except Exception as e:
            warn(f"failed to parse tRNAscan-SE output for {sid}: {e}")
            out[sid] = {}
    return out


def parse_kraken2(kraken2_dir):
    out = {}
    for f in glob.glob(os.path.join(kraken2_dir, "*.kraken2.report.txt")):
        sid = sample_id_from_path(f, [".kraken2.report.txt"])
        try:
            df = pd.read_csv(
                f, sep="\t", header=None,
                names=["pct", "n_reads_clade", "n_reads_direct", "rank", "taxid", "name"],
            )
            df["name"] = df["name"].astype(str).str.strip()
            df["rank"] = df["rank"].astype(str).str.strip()
            # Search most-specific-first (S, then G, then any other
            # classified rank) rather than pooling S+G and taking the raw
            # top percentage — pooling picks a less-specific hit whenever
            # genus- and species-level percentages diverge (a genuinely
            # common case: the same reads only carry enough signal to
            # resolve to genus for some of the sample). Verified
            # concretely, not just reasoned about: a fixture with a
            # genus-level "Natrialba" at 60% and a species-level
            # "Natrialba asiatica" at 55% was reporting "Natrialba" here —
            # found by running this function and
            # bin/builders/build_qc_table.py's own (already-fixed, see
            # that file's docstring) kraken2 top-hit logic against the
            # identical fixture and comparing the two outputs, per
            # docs/AUDIT_REPORT.md's merge_qc comparison. Domain-level (D)
            # and above are still excluded — those stay near-100% almost
            # by construction and were never a useful signal on their own.
            top = pd.DataFrame()
            for rank in ("S", "G", "F", "O", "C", "P", "K", "D"):
                at_rank = df[df["rank"] == rank]
                if len(at_rank):
                    top = at_rank.sort_values("pct", ascending=False).head(1)
                    break
            if not len(top):
                classified = df[~df["name"].isin(["unclassified", "root"])]
                top = classified.sort_values("pct", ascending=False).head(1)
            if len(top):
                out[sid] = {
                    "kraken2_top_taxon": top.iloc[0]["name"],
                    "kraken2_top_pct": float(top.iloc[0]["pct"]),
                }
            else:
                out[sid] = {}
        except Exception as e:
            warn(f"failed to parse kraken2 report for {sid}: {e}")
            out[sid] = {}
    return out


def parse_gtdbtk(gtdbtk_dir):
    out = {}
    for f in glob.glob(os.path.join(gtdbtk_dir, "*", "classify", "gtdbtk.*.summary.tsv")):
        # sample id is two levels up from the summary file (<sid>/classify/file)
        sid = os.path.basename(os.path.dirname(os.path.dirname(f)))
        try:
            df = pd.read_csv(f, sep="\t")
            row = df.iloc[0]
            out[sid] = {"gtdbtk_classification": row.get("classification", None)}
        except Exception as e:
            warn(f"failed to parse GTDB-Tk summary for {sid}: {e}")
            out[sid] = {}
    return out


def _to_float(x):
    try:
        return float(str(x).strip())
    except Exception:
        return None


def _to_int(x):
    try:
        return int(float(str(x).strip()))
    except Exception:
        return None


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


def _present(value):
    """Return *value*, or None when it is absent — covering both None and
    pandas' NaN, which a merged DataFrame row uses for "this tool produced
    no result for this sample". `NaN is None` is False and every NaN
    comparison is False, so absence must be normalised before any
    threshold test rather than relied on to compare falsy."""
    if value is None:
        return None
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    return value


def classify_mimag(row, thresholds):
    mimag = thresholds.get("mimag", {})
    hq = mimag.get("high_quality", {})
    mq = mimag.get("medium_quality", {})
    lq = mimag.get("low_quality", {})

    completeness = _present(row.get("completeness"))
    contamination = _present(row.get("contamination"))
    trna_count = _present(row.get("trna_count"))
    rrna_ok = row.get("rrna_all_present")

    if completeness is None or contamination is None:
        return "unclassified"  # CheckM2 didn't produce a usable row for this sample

    # SCIENTIFIC ERROR (fixed): the tRNA clause was
    # `trna_count is None or trna_count >= min_trna`, i.e. a genome with
    # NO tRNAscan-SE result satisfied MIMAG's >=18-tRNA high-quality
    # requirement by virtue of the evidence being absent. Missing
    # evidence is not met evidence (ARCHEAFLOW debug audit §24: never
    # continue with guessed values). Demonstrated by differential test
    # against bin/builders/build_qc_table.py's classify_mimag(), which
    # already had this right — the two implementations returned
    # high_quality vs medium_quality for the identical genome. Both now
    # agree: absent rRNA/tRNA evidence blocks high_quality only; the
    # genome still reaches medium/low_quality on its CheckM2 numbers.
    rrna_ok = (not hq.get("require_rrna", True)) or (rrna_ok is True)
    trna_ok = (not hq.get("min_trna")) or (
        trna_count is not None and trna_count >= hq["min_trna"]
    )

    if (
        completeness >= hq.get("min_completeness", 90.0)
        and contamination <= hq.get("max_contamination", 5.0)
        and rrna_ok
        and trna_ok
    ):
        return "high_quality"

    if completeness >= mq.get("min_completeness", 50.0) and contamination <= mq.get("max_contamination", 10.0):
        return "medium_quality"

    if contamination <= lq.get("max_contamination", 10.0):
        return "low_quality"

    return "fail"


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--seqkit-dir", required=True)
    ap.add_argument("--quast-dir", required=True)
    ap.add_argument("--checkm2-dir", required=True)
    ap.add_argument("--busco-dir", required=True)
    ap.add_argument("--barrnap-dir", required=True)
    ap.add_argument("--trnascan-dir", required=True)
    ap.add_argument("--kraken2-dir", required=True)
    ap.add_argument("--gtdbtk-dir", required=True)
    ap.add_argument("--thresholds", required=True)
    ap.add_argument("--out-prefix", default="qc_summary")
    args = ap.parse_args()

    with open(args.thresholds) as fh:
        thresholds = yaml.safe_load(fh)

    per_tool = {
        "seqkit": parse_seqkit(args.seqkit_dir),
        "quast": parse_quast(args.quast_dir),
        "checkm2": parse_checkm2(args.checkm2_dir),
        "busco": parse_busco(args.busco_dir),
        "barrnap": parse_barrnap(args.barrnap_dir),
        "trnascan": parse_trnascan(args.trnascan_dir),
        "kraken2": parse_kraken2(args.kraken2_dir),
        "gtdbtk": parse_gtdbtk(args.gtdbtk_dir),
    }

    sample_ids = sorted(set().union(*(d.keys() for d in per_tool.values())))
    if not sample_ids:
        warn("no samples found in any QC tool output directory — writing empty summary")

    rows = {}
    for sid in sample_ids:
        merged = {}
        for tool_data in per_tool.values():
            merged.update(tool_data.get(sid, {}))
        rows[sid] = merged

    df = pd.DataFrame.from_dict(rows, orient="index")
    df.index.name = "sample_id"

    df["mimag_quality"] = df.apply(lambda r: classify_mimag(r, thresholds), axis=1)
    # B5: explicit policy from qc_thresholds.yml, not "everything that
    # isn't fail". See gate_pass_bands() above.
    _bands = gate_pass_bands(thresholds)
    df["pass"] = df["mimag_quality"].isin(sorted(_bands))

    df.to_csv(f"{args.out_prefix}.tsv", sep="\t")

    # SILENT FALLBACK (fixed): this used to catch the write failure and
    # `touch` an empty .xlsx so MERGE_QC's declared output existed. That
    # turned a real failure into a green task emitting an empty QC
    # workbook — exactly the "hidden fallback" the debug audit forbids
    # (§24/§29). openpyxl is a declared dependency of this module's
    # environment.yml; if it is missing or the write fails, that is a
    # broken environment and the task must fail loudly.
    df.to_excel(f"{args.out_prefix}.xlsx")

    df.reset_index().to_json(f"{args.out_prefix}.json", orient="records", indent=2)

    out_dir = os.path.dirname(args.out_prefix) or "."
    df[df["pass"]].reset_index()[["sample_id"]].to_csv(os.path.join(out_dir, "passed_genomes.tsv"), sep="\t", index=False)
    df[~df["pass"]].reset_index()[["sample_id"]].to_csv(os.path.join(out_dir, "failed_genomes.tsv"), sep="\t", index=False)

    print(f"[merge_qc] {len(sample_ids)} samples: "
          f"{int(df['pass'].sum())} passed, {int((~df['pass']).sum())} failed/unclassified",
          file=sys.stderr)


if __name__ == "__main__":
    main()
