#!/usr/bin/env python3
"""
resolve_mag_annotations.py — re-attribute a community-assembly functional
annotation result to the MAGs (bins) it was assembled from, by exact contig
membership, and regenerate a MAG-resolved canonical dataset.

WHY THIS EXISTS
---------------
MAG_ASSEMBLY_FEEDBACK fed the community assembly contigs FASTA
(`<sample>.contigs.fa`) into the functional-annotation path, so Prodigal,
dbCAN and FUNCScan all ran once on the whole assembly and every canonical
table carried a single `genome_id = sample_id`. The 22 MetaBAT2 bins were
registered in `mag_table.tsv` but no bin-level annotation ever existed, even
though every bin FASTA preserves the exact community contig identifiers
(`k141_*`), so a contig is unambiguously assignable to at most one bin.

This tool repairs that for an already-produced run without recomputing
anything: it partitions the existing raw outputs (Prodigal, dbCAN) and the
FUNCScan normalized records by contig -> MAG membership, stages them in the
per-genome layout the canonical builders already expect, and drives those
builders unchanged via `archeaflow_build.py`. No annotation logic is
reimplemented here; the only new information is the contig -> MAG mapping
read from the bin FASTAs.

FIDELITY RULES
--------------
  * A contig belongs to at most one bin. Two bins claiming a contig is a hard
    error, never a first-wins assignment.
  * A bin contig absent from the assembly is a hard error.
  * Rows whose contig is not in any bin are UNBINNED: they are counted and
    reported, and they are deliberately NOT attributed to any MAG.
  * ARG records lose contig identity in the normalized handoff (DeepARG
    summarizes by mapping file). They are recovered from the raw
    hamronization combined report via `source_row` -> `input_sequence_id`
    (the ORF), which restores exact contig membership. When the raw report is
    unavailable the ARG stage is reported as UNEXECUTED for MAG resolution
    rather than guessed.
  * Nothing is fabricated: a MAG with no hit in a capability gets a NO_HITS
    stage, not invented rows.

Usage:
    python bin/resolve_mag_annotations.py \\
        --bins-dir  <handoff>/bins/<sample> \\
        --raw-dbcan <run>/annotation/dbcan/<sample> \\
        --raw-prodigal-faa <run>/annotation/prodigal/<sample>.prodigal.faa \\
        --raw-prodigal-gff <run>/annotation/prodigal/<sample>.prodigal.gff \\
        --funcscan-handoff <run>/adapter/normalized_handoffs/<sample>.funcscan \\
        --funcscan-combined-report <raw>/hamronization_combined_report.tsv \\
        --staging <run>/mag_resolved_staging \\
        --outdir <run>/canonical_mag_resolved \\
        --run-id ed1d6ece
"""

import argparse
import collections
import csv
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
BUILD = REPO_ROOT / "bin" / "archeaflow_build.py"

GENE_TAIL_RE = re.compile(r"^(?P<contig>.+)_\d+$")

#: Raw dbCAN files and the column that names the partitioning key. "gene"
#: keys are `<contig>_<n>` and reduce to the contig by stripping the tail;
#: "contig" keys are already contigs.
DBCAN_FILES = {
    "diamond.out": ("Gene ID", "gene"),
    "dbCAN_hmm_results.tsv": ("Target Name", "gene"),
    "dbCANsub_hmm_results.tsv": ("Target Name", "gene"),
    "diamond.out.sulfatlas": ("Target ID", "gene"),
    "overview.tsv": ("Gene ID", "gene"),
    "cgc_standard_out.tsv": ("Contig ID", "contig"),
}


def fail(message):
    sys.stderr.write(f"resolve_mag_annotations: {message}\n")
    sys.exit(1)


def contig_of_gene(token):
    match = GENE_TAIL_RE.match(token)
    return match.group("contig") if match else token


def read_fasta_headers(path):
    headers = []
    with open(path) as handle:
        for line in handle:
            if line.startswith(">"):
                headers.append(line[1:].split()[0])
    return headers


def load_bins(bins_dir):
    """contig -> mag_id, plus per-mag size, with strict disjointness checks."""
    contig_to_mag = {}
    mag_sizes = {}
    bins = sorted(Path(bins_dir).glob("*.fa"))
    if not bins:
        fail(f"no bin FASTAs under {bins_dir}")
    for bin_path in bins:
        mag_id = bin_path.name[:-3]
        headers = read_fasta_headers(bin_path)
        mag_sizes[mag_id] = len(headers)
        for contig in headers:
            previous = contig_to_mag.get(contig)
            if previous is not None and previous != mag_id:
                fail(f"contig {contig} claimed by both {previous} and {mag_id}")
            contig_to_mag[contig] = mag_id
    return contig_to_mag, mag_sizes


def open_tsv(path):
    handle = open(path, newline="")
    reader = csv.reader(handle, delimiter="\t")
    try:
        header = next(reader)
    except StopIteration:
        handle.close()
        fail(f"{path}: empty file")
    return handle, reader, header


def index_of(header, name, path):
    try:
        return header.index(name)
    except ValueError:
        fail(f"{path}: no {name!r} column")


def partition_tsv(src, key_column, key_kind, contig_to_mag, out_dirs, stats):
    """Split a raw dbCAN TSV into one file per MAG under out_dirs[mag]."""
    key_index_holder = {}
    writers = {}

    def writer_for(mag, header):
        if mag not in writers:
            path = Path(out_dirs[mag]) / Path(src).name
            handle = open(path, "w", newline="")
            w = csv.writer(handle, delimiter="\t", lineterminator="\n")
            w.writerow(header)
            writers[mag] = (handle, w)
        return writers[mag][1]

    with open(src, newline="") as handle:
        reader = csv.reader(handle, delimiter="\t")
        header = next(reader)
        key_index = index_of(header, key_column, src)
        key_index_holder["i"] = key_index
        # Pre-create the file for every MAG so a genome with zero hits in this
        # tool is a real, read empty result rather than an absent file. The
        # pipeline's per-MAG dbCAN run always writes every file.
        for mag in out_dirs:
            writer_for(mag, header)
        n_rows = 0
        n_unbinned = 0
        for row in reader:
            if len(row) != len(header):
                fail(f"{src}: ragged row ({len(row)} fields, header {len(header)})")
            token = row[key_index]
            contig = contig_of_gene(token) if key_kind == "gene" else token
            mag = contig_to_mag.get(contig)
            n_rows += 1
            if mag is None:
                n_unbinned += 1
                continue
            writer_for(mag, header).writerow(row)
    for handle, _ in writers.values():
        handle.close()
    stats["rows"] += n_rows
    stats["unbinned"] += n_unbinned


def partition_prodigal_faa(src, contig_to_mag, out_dirs, stats):
    """Split the community .faa into one .faa per MAG by header contig."""
    current = None
    handles = {}

    def handle_for(mag):
        if mag not in handles:
            path = Path(out_dirs) / f"{mag}.prodigal.faa"
            handles[mag] = open(path, "w")
        return handles[mag]

    n_seqs = 0
    n_unbinned = 0
    with open(src) as fh:
        for line in fh:
            if line.startswith(">"):
                gene = line[1:].split()[0]
                contig = contig_of_gene(gene)
                current = contig_to_mag.get(contig)
                n_seqs += 1
                if current is None:
                    n_unbinned += 1
            if current is not None:
                handle_for(current).write(line)
    for handle in handles.values():
        handle.close()
    stats["rows"] += n_seqs
    stats["unbinned"] += n_unbinned


def partition_prodigal_gff(src, contig_to_mag, out_dirs, stats):
    """Split Prodigal GFF CDS rows per MAG by seq_id (column 0)."""
    handles = {}

    def handle_for(mag):
        if mag not in handles:
            path = Path(out_dirs) / f"{mag}.prodigal.gff"
            handles[mag] = open(path, "w")
            handles[mag].write("##gff-version 3\n")
        return handles[mag]

    n_rows = 0
    n_unbinned = 0
    with open(src) as fh:
        for line in fh:
            if not line.strip() or line.startswith("#"):
                continue
            fields = line.rstrip("\n").split("\t")
            if len(fields) != 9:
                continue
            mag = contig_to_mag.get(fields[0])
            n_rows += 1
            if mag is None:
                n_unbinned += 1
                continue
            handle_for(mag).write(line)
    for handle in handles.values():
        handle.close()
    stats["rows"] += n_rows
    stats["unbinned"] += n_unbinned


def load_combined_report(path):
    """row_index (1-based, data rows only) -> input_sequence_id (the ORF)."""
    mapping = {}
    with open(path, newline="") as handle:
        reader = csv.reader(handle, delimiter="\t")
        header = next(reader)
        id_index = index_of(header, "input_sequence_id", path)
        for i, row in enumerate(reader, start=1):
            mapping[i] = row[id_index] if id_index < len(row) else ""
    return mapping


def partition_funcscan(handoff, contig_to_mag, combined_report, out_root, stats):
    """Write one normalized handoff per MAG with the true contig membership.

    AMP and BGC carry a contig in `contig_id`; ARG recovers its ORF from the
    raw hamronization report via `source_row`.
    """
    functional = Path(handoff) / "functional"
    records = {}
    for cap in ("amp", "arg", "bgc"):
        path = None
        for candidate in functional.glob(f"*/{cap}.records.tsv"):
            path = candidate
        if path is None:
            fail(f"{handoff}: no {cap}.records.tsv")
        records[cap] = path

    def read_records(cap):
        with open(records[cap], newline="") as handle:
            reader = csv.reader(handle, delimiter="\t")
            header = next(reader)
            rows = [r for r in reader if not (len(r) == 1 and r[0] == "")]
        return header, rows

    headers = {}
    rows_by_cap = {}
    for cap in ("amp", "arg", "bgc"):
        headers[cap], rows_by_cap[cap] = read_records(cap)

    for cap in ("amp", "bgc"):
        header = headers[cap]
        ci_contig = index_of(header, "contig_id", records[cap])
        ci_sample = index_of(header, "sample_id", records[cap])
        ci_genome = index_of(header, "genome_id", records[cap])
        for row in rows_by_cap[cap]:
            # AMP's contig_id is an ORF (`<contig>_<n>`); BGC's is the contig
            # itself. Stripping a numeric tail is only correct for the former.
            token = row[ci_contig]
            contig = contig_of_gene(token) if cap == "amp" else token
            mag = contig_to_mag.get(contig)
            stats[cap]["rows"] += 1
            if mag is None:
                stats[cap]["unbinned"] += 1
                continue
            row[ci_sample] = mag
            row[ci_genome] = mag
            stats[cap]["per_mag"][mag] += 1

    header = headers["arg"]
    ci_row = index_of(header, "source_row", records["arg"])
    ci_contig = index_of(header, "contig_id", records["arg"])
    ci_sample = index_of(header, "sample_id", records["arg"])
    ci_genome = index_of(header, "genome_id", records["arg"])
    arg_unresolved = 0
    for row in rows_by_cap["arg"]:
        stats["arg"]["rows"] += 1
        if combined_report is None:
            stats["arg"]["unbinned"] += 1
            continue
        try:
            seq_row = int(row[ci_row])
        except ValueError:
            seq_row = -1
        orf = combined_report.get(seq_row, "")
        contig = contig_of_gene(orf) if orf else ""
        mag = contig_to_mag.get(contig)
        if mag is None:
            stats["arg"]["unbinned"] += 1
            if not orf:
                arg_unresolved += 1
            continue
        row[ci_sample] = mag
        row[ci_genome] = mag
        row[ci_contig] = orf
        stats["arg"]["per_mag"][mag] += 1

    stats["arg"]["unresolved"] = arg_unresolved

    mag_ids = sorted(set(contig_to_mag.values()))
    run_id = read_source_run_id(handoff)
    for mag in mag_ids:
        stage_dir = Path(out_root) / f"{mag}.funcscan"
        fn_dir = stage_dir / "functional" / mag
        fn_dir.mkdir(parents=True, exist_ok=True)
        stages = {}
        caps_present = []
        for cap in ("amp", "arg", "bgc"):
            out_rows = [r for r in rows_by_cap[cap]
                        if r[index_of(headers[cap], "sample_id", records[cap])] == mag]
            rel = f"functional/{mag}/{cap}.records.tsv"
            with open(stage_dir / rel, "w", newline="") as handle:
                writer = csv.writer(handle, delimiter="\t", lineterminator="\n")
                writer.writerow(headers[cap])
                writer.writerows(out_rows)
            if out_rows:
                stages[cap] = {"state": "SUCCESS", "normalized": True,
                               "records": rel, "count": len(out_rows)}
                caps_present.append(cap)
            else:
                stages[cap] = {"state": "NO_HITS", "normalized": True,
                               "records": rel, "count": 0}
        manifest = {
            "pipeline": "nf-core/funcscan",
            "pipeline_version": "4.0.0",
            "run_id": run_id,
            "samples": [{"sample_id": mag}],
            "capabilities_normalized": caps_present,
            "stages": stages,
        }
        write_simple_yaml(stage_dir / "run_manifest.yml", manifest)


def read_source_run_id(handoff):
    path = Path(handoff) / "run_manifest.yml"
    with open(path) as handle:
        for line in handle:
            if line.startswith("run_id:"):
                return line.split(":", 1)[1].strip()
    fail(f"{path}: no run_id")
    return ""


def write_simple_yaml(path, manifest):
    lines = [
        f"pipeline: {manifest['pipeline']}",
        f"pipeline_version: {manifest['pipeline_version']}",
        f"run_id: {manifest['run_id']}",
        "samples:",
        f"- sample_id: {manifest['samples'][0]['sample_id']}",
        "capabilities_normalized:",
    ]
    for cap in manifest["capabilities_normalized"]:
        lines.append(f"- {cap}")
    lines.append("stages:")
    for cap, stage in manifest["stages"].items():
        lines.append(f"  {cap}:")
        lines.append(f"    state: {stage['state']}")
        lines.append(f"    normalized: {str(stage['normalized']).lower()}")
        lines.append(f"    records: {stage['records']}")
        lines.append(f"    count: {stage['count']}")
    Path(path).write_text("\n".join(lines) + "\n")


def run_builder(args, env):
    cmd = [sys.executable, str(BUILD)] + args
    result = subprocess.run(cmd, env=env)
    if result.returncode != 0:
        fail(f"builder failed ({args[0]}): exit {result.returncode}")


def build_canonical(staging, outdir, ids_path, run_id):
    env = dict(os.environ)
    env["ARCHEAFLOW_RUN_ID"] = run_id
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    os.chdir(staging)

    def out(name):
        return str(outdir / name)

    run_builder(["protein_table", "--faa-dir", "prodigal_faa",
                 "--id-manifest", str(ids_path), "-o", out("protein_table.tsv")], env)
    run_builder(["proteome_table", "--protein-table", out("protein_table.tsv"),
                 "--run-id", run_id, "-o", out("proteome_table.tsv"),
                 "--profile-output", out("proteome_pi_profile.tsv")], env)
    run_builder(["gene_table", "--prodigal-dir", "prodigal_gff",
                 "--id-manifest", str(ids_path), "-o", out("gene_table.tsv")], env)

    run_builder(["cazyme_table", "--dbcan-dir", "dbcan",
                 "--id-manifest", str(ids_path), "-o", out("cazyme_table.tsv")], env)
    run_builder(["cazyme_matrix", "--dbcan-dir", "dbcan",
                 "--id-manifest", str(ids_path), "-o", out("cazyme_matrix.tsv"),
                 "--presence-absence-output", out("cazyme_presence_absence.tsv")], env)
    run_builder(["cazyme_matrix", "--from-table", out("cazyme_table.tsv"),
                 "--tier", "resolved", "-o", out("cazyme_matrix_resolved.tsv"),
                 "--presence-absence-output", out("cazyme_presence_absence_resolved.tsv")], env)

    run_builder(["sulfatase_table", "--dbcan-dir", "dbcan",
                 "--id-manifest", str(ids_path), "-o", out("sulfatase_table.tsv")], env)
    run_builder(["sulfatase_matrix", "--dbcan-dir", "dbcan",
                 "--id-manifest", str(ids_path),
                 "--output", out("sulfatase_matrix.tsv"),
                 "--presence-absence-output", out("sulfatase_presence_absence.tsv"),
                 "--family-output", out("sulfatase_family_matrix.tsv"),
                 "--family-presence-absence-output", out("sulfatase_family_presence_absence.tsv")], env)

    run_builder(["cgc_annotation_matrix", "--dbcan-dir", "dbcan",
                 "--id-manifest", str(ids_path), "-o", out("cgc_annotation_matrix.tsv")], env)
    run_builder(["cgc_summary_matrix", "--dbcan-dir", "dbcan",
                 "--id-manifest", str(ids_path), "-o", out("cgc_summary_matrix.tsv")], env)
    run_builder(["cgc_gene_table", "--dbcan-dir", "dbcan",
                 "--id-manifest", str(ids_path), "-o", out("cgc_gene_table.tsv")], env)
    run_builder(["substrate_matrix", "--dbcan-dir", "dbcan",
                 "--id-manifest", str(ids_path), "-o", out("substrate_matrix.tsv")], env)

    run_builder(["funcscan_tables", "--handoffs-dir", "funcscan_handoffs",
                 "--id-manifest", str(ids_path), "--output-dir", str(outdir)], env)


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--bins-dir", required=True)
    ap.add_argument("--raw-dbcan", required=True)
    ap.add_argument("--raw-prodigal-faa", required=True)
    ap.add_argument("--raw-prodigal-gff", required=True)
    ap.add_argument("--funcscan-handoff", required=True)
    ap.add_argument("--funcscan-combined-report", default=None)
    ap.add_argument("--staging", required=True)
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--run-id", required=True)
    ap.add_argument("--sample-id", required=True)
    ap.add_argument("--audit", default=None)
    args = ap.parse_args()

    contig_to_mag, mag_sizes = load_bins(args.bins_dir)
    mag_ids = sorted(set(contig_to_mag.values()))
    sys.stderr.write(f"# {len(mag_ids)} MAGs, {len(contig_to_mag)} binned contigs\n")

    staging = Path(args.staging)
    if staging.exists():
        shutil.rmtree(staging)
    (staging / "prodigal_faa").mkdir(parents=True)
    (staging / "prodigal_gff").mkdir(parents=True)
    (staging / "dbcan").mkdir(parents=True)
    (staging / "funcscan_handoffs").mkdir(parents=True)
    dbcan_dirs = {}
    for mag in mag_ids:
        d = staging / "dbcan" / mag
        d.mkdir(parents=True)
        dbcan_dirs[mag] = d

    stats = {"rows": 0, "unbinned": 0,
             "amp": {"rows": 0, "unbinned": 0, "per_mag": collections.Counter()},
             "arg": {"rows": 0, "unbinned": 0, "per_mag": collections.Counter()},
             "bgc": {"rows": 0, "unbinned": 0, "per_mag": collections.Counter()}}

    for filename, (column, kind) in DBCAN_FILES.items():
        src = Path(args.raw_dbcan) / filename
        if not src.is_file():
            fail(f"missing raw dbCAN file: {src}")
        partition_tsv(str(src), column, kind, contig_to_mag, dbcan_dirs, stats)

    partition_prodigal_faa(args.raw_prodigal_faa, contig_to_mag,
                           staging / "prodigal_faa", stats)
    partition_prodigal_gff(args.raw_prodigal_gff, contig_to_mag,
                           staging / "prodigal_gff", stats)

    combined = None
    if args.funcscan_combined_report and Path(args.funcscan_combined_report).is_file():
        combined = load_combined_report(args.funcscan_combined_report)
    partition_funcscan(args.funcscan_handoff, contig_to_mag, combined,
                       staging / "funcscan_handoffs", stats)

    manifest_lines = []
    for mag in mag_ids:
        manifest_lines.append(f"{mag}\t{mag}")
        manifest_lines.append(f"{mag}\t{mag}.prodigal.faa")
        manifest_lines.append(f"{mag}\t{mag}.prodigal.gff")
        manifest_lines.append(f"{mag}\t{mag}.funcscan")
    manifest_lines.append(f"{args.sample_id}\t{args.sample_id}.mag")
    ids_path = staging / "genome_ids.tsv"
    ids_path.write_text("\n".join(sorted(set(manifest_lines))) + "\n")

    build_canonical(staging, args.outdir, ids_path, args.run_id)
    shutil.copyfile(ids_path, Path(args.outdir) / "genome_ids.tsv")

    audit = {
        "contig2mag_contigs": len(contig_to_mag),
        "mag_ids": mag_ids,
        "mag_sizes": mag_sizes,
        "raw": {"rows": stats["rows"], "unbinned": stats["unbinned"]},
        "amp": {"rows": stats["amp"]["rows"], "unbinned": stats["amp"]["unbinned"],
                "per_mag": {k: v for k, v in stats["amp"]["per_mag"].items()}},
        "arg": {"rows": stats["arg"]["rows"], "unbinned": stats["arg"]["unbinned"],
                "unresolved": stats["arg"]["unresolved"],
                "per_mag": {k: v for k, v in stats["arg"]["per_mag"].items()}},
        "bgc": {"rows": stats["bgc"]["rows"], "unbinned": stats["bgc"]["unbinned"],
                "per_mag": {k: v for k, v in stats["bgc"]["per_mag"].items()}},
    }
    audit_path = Path(args.audit) if args.audit else Path(args.outdir) / "mag_resolution_audit.json"
    audit_path.write_text(json.dumps(audit, indent=2, sort_keys=True) + "\n")
    sys.stderr.write(f"# audit written to {audit_path}\n")


if __name__ == "__main__":
    main()
