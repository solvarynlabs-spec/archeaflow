#!/usr/bin/env python3
"""
build_mag_table.py — registers MAG05 recovered binned genomes as the canonical
MAG table (MAG05-C).

This is the 2G-C bridge between the adapter boundary and the canonical layer
for the MAG adapter. It reads the normalized handoff ADAPTER_RESULT_CONSUMER
transports from a SUCCESS MAG05 envelope — a directory whose run_manifest.yml
(manifest_version "1.1") describes the run and whose layout carries the
recovered bins, their QC, and their taxonomy — and projects one row per MAG
into results/canonical/mag_table.tsv (docs/DATA_CONTRACTS.md "MAG",
core/canonical/schemas/mag.schema.yml).

It is a builder in the full builder_common sense:

  - identity is never guessed: genome_id comes from the id-manifest written
    by the Nextflow layer (meta-authoritative) and must agree with the sample
    the handoff itself declares. The adapter record's mag.genome_id is NEVER
    read: it equals the adapter's own MAG handle and is not parent identity.
    Without a manifest (standalone/CLI/test mode) the identity is the
    sample_id the handoff declares.
  - canonical registration requires manifest_version "1.1": v1.1 introduced
    the run_id / binner / native_bin_id / fasta fields, and registering a
    v1.0 handoff would silently lose them. v1.0 tolerance is a parser
    property of the adapter, not of this layer.
  - it only ever transcribes validated cells. completeness/contamination are
    the normalized QC values verbatim; classification is the GTDB-Tk lineage
    verbatim (never rank-split); assembler comes only from the parent seam
    (--assembler), never from filenames or outputs; taxonomy_tool_version is
    left empty because no producer emits it.
  - binqc_status carries "SKIPPED" exactly when the handoff has no QC
    evidence for that MAG (its qc/<sample>/<mag_id>_qc.tsv is absent);
    taxonomy_status likewise when the handoff declares no taxonomy. Empty
    means the stage ran, its values sitting in the other columns. No MIMAG
    pass semantics, no quality verdict, no fabricated statuses.
  - every path that lands in the table is normalized-root-relative and is
    verified to resolve inside the handoff on disk; absolute paths and
    paths escaping the root are loud errors, never transcribed.
  - output is deterministic and idempotent, one row per (genome_id, mag_id)
    and the pair unique across the whole table.

Usage:
    python build_mag_table.py \\
        --handoffs-dir mag_handoffs \\
        --id-manifest $ids \\
        --assembler '${params.mag_assembler}' \\
        --output-dir canonical

Directory layout: handoffs-dir holds one copied normalized root per genome
(each staged under its id-manifest name), each with run_manifest.yml and the
assembly/, bins/, qc/ and taxonomy/ trees its mags reference.
"""

import argparse
import csv
import glob
import os
import sys
from typing import Dict, List, Mapping, Optional, Tuple

import pandas as pd
import yaml

from builder_common import load_id_manifest, write_canonical

#: Canonical MAG05 handoff version this layer registers. v1.1 added the fields
#: that would otherwise be silently lost from the canonical table.
MANIFEST_VERSION = "1.1"
PIPELINE = "nf-core/mag"

#: The canonical MAG table's columns, in the exact output order frozen in
#: core/canonical/schemas/mag.schema.yml. Columns 1-7 are the required ones.
COLUMNS = (
    "genome_id", "sample_id", "mag_id", "bin_fasta", "source_assembly",
    "pipeline", "pipeline_version", "binner", "assembler", "run_id",
    "native_bin_id", "completeness", "contamination", "binqc_status",
    "mag_qc_status", "classification", "taxonomy_status", "taxonomy_framework",
    "taxonomy_tool", "taxonomy_database", "taxonomy_database_release",
    "taxonomy_marker_set", "taxonomy_tool_version",
)
REQUIRED_COLUMNS = frozenset(COLUMNS[:7])

#: The normalized MAG layout convention within a handoff root.
ASSEMBLY_REL = "assembly/{sample}/{sample}.contigs.fa"
QC_REL = "qc/{sample}/{mag_id}_qc.tsv"
TAXONOMY_SUMMARY_REL = "taxonomy/{sample}/gtdbtk.ar122.summary.tsv"
TAXONOMY_METADATA_REL = "taxonomy/{sample}/taxonomy_metadata.yml"

#: Fields a normalized taxonomy block / taxonomy_metadata.yml may declare.
#: A taxonomy block carrying any other key contradicts the v1.1 metadata
#: contract and is refused rather than silently dropped.
TAXONOMY_METADATA_FIELDS = (
    "framework", "tool", "database", "database_release", "marker_set",
)

SKIPPED = "SKIPPED"

#: Per-MAG quality verdict. "MAG recovered" and "MAG quality assessed" are
#: different facts and the table must not conflate them: MAG05 recovers a bin
#: whatever its quality, and this records whether the run produced the
#: completeness/contamination evidence that would let a consumer judge it.
#:
#: ASSESSED is written only when the handoff actually carries the QC record
#: (qc/<sample>/<mag_id>_qc.tsv) whose values are transcribed into the
#: completeness/contamination columns. UNASSESSED means no such evidence
#: exists, so both of those columns stay empty. It is deliberately NOT a
#: quality verdict: an UNASSESSED bin is neither good nor bad here, it is
#: simply unmeasured, and nothing downstream may read it as passing.
QC_ASSESSED = "ASSESSED"
QC_UNASSESSED = "UNASSESSED"


class HandoffError(Exception):
    """A handoff violates the MAG05-C contract; the canonical build stops."""


def _handoff_dirs(handoffs_dir: str) -> List[str]:
    """The staged per-genome handoff directories, in a deterministic order."""
    return sorted(m for m in glob.glob(os.path.join(handoffs_dir, "*"))
                  if os.path.isdir(m))


def _read_run_manifest(handoff: str) -> dict:
    """run_manifest.yml of one handoff, loud on any malformation."""
    path = os.path.join(handoff, "run_manifest.yml")
    if not os.path.isfile(path):
        raise HandoffError(f"{handoff}: no run_manifest.yml in the normalized handoff")
    try:
        with open(path, encoding="utf-8") as fh:
            data = yaml.safe_load(fh)
    except (OSError, yaml.YAMLError) as exc:
        raise HandoffError(f"{handoff}: cannot read run_manifest.yml: {exc}") from exc
    if not isinstance(data, dict):
        raise HandoffError(f"{handoff}: run_manifest.yml must be a YAML mapping")
    return data


def _check_manifest_version(data: dict, handoff: str) -> None:
    """Canonical registration requires the v1.1 handoff."""
    declared = data.get("manifest_version")
    if declared == MANIFEST_VERSION:
        return
    if str(declared) == "1.0":
        raise HandoffError(
            f"{handoff}: the handoff is a v1.0 manifest; canonical registration "
            f"requires manifest_version {MANIFEST_VERSION!r}. v1.0 is tolerated "
            f"by the adapter parser, but registering it here would silently lose "
            f"the v1.1 fields (run_id, binner, native_bin_id, fasta)."
        )
    raise HandoffError(
        f"{handoff}: run_manifest must declare manifest_version {MANIFEST_VERSION!r} "
        f"(got {declared!r})"
    )


def _single_sample(data: dict, handoff: str) -> str:
    """The one sample_id a MAG05 handoff may carry."""
    samples = data.get("samples")
    if not isinstance(samples, list) or len(samples) != 1:
        raise HandoffError(
            f"{handoff}: run_manifest.yml must declare exactly one sample "
            f"(got {samples!r}); a multi-sample handoff has no single "
            f"registerable identity"
        )
    sample = samples[0]
    if not isinstance(sample, dict):
        raise HandoffError(f"{handoff}: run_manifest.yml samples[0] must be a mapping")
    sample_id = sample.get("sample_id")
    if not isinstance(sample_id, str) or not sample_id.strip():
        raise HandoffError(
            f"{handoff}: run_manifest.yml samples[0].sample_id is missing or empty"
        )
    return sample_id


def _validate_relative(handoff: str, rel: str, purpose: str) -> str:
    """Validate a normalized-root-relative artifact reference and return the
    normalised relative path.

    The reference must be relative, must stay inside the handoff after
    normalisation (no escaping ``..``), and the file it names must exist on
    disk. Neither an absolute path nor an outside-root path may ever be
    transcribed into the canonical table.
    """
    if os.path.isabs(rel):
        raise HandoffError(
            f"{handoff}: {purpose} must be normalized-root-relative, got an "
            f"absolute path {rel!r}"
        )
    resolved = os.path.normpath(os.path.join(handoff, rel))
    root = os.path.normpath(handoff)
    if not resolved.startswith(root + os.sep):
        raise HandoffError(
            f"{handoff}: {purpose} {rel!r} resolves outside the handoff directory"
        )
    if not os.path.isfile(resolved):
        raise HandoffError(f"{handoff}: declared {purpose} does not exist: {resolved}")
    return os.path.normpath(rel)


def _read_qc(handoff: str, sample_id: str, mag_id: str) -> Optional[Tuple[str, str]]:
    """The normalized MAG QC record, or None when the stage left no evidence.

    The QC file is the layout convention qc/<sample>/<mag_id>_qc.tsv with the
    fixed header mag_id<TAB>completeness<TAB>contamination and exactly one
    data row. A file that exists but is malformed is a loud error, never a
    SKIPPED.
    """
    rel = QC_REL.format(sample=sample_id, mag_id=mag_id)
    path = os.path.join(handoff, rel)
    if not os.path.isfile(path):
        return None
    try:
        with open(path, newline="", encoding="utf-8") as fh:
            parsed = list(csv.reader(fh, delimiter="\t"))
    except (OSError, csv.Error) as exc:
        raise HandoffError(f"{handoff}: cannot read {path}: {exc}") from exc
    if len(parsed) != 2 or parsed[0] != ["mag_id", "completeness", "contamination"]:
        raise HandoffError(
            f"{handoff}: {path} is not a normalized MAG QC file; expected the "
            f"header mag_id<TAB>completeness<TAB>contamination and exactly one "
            f"data row"
        )
    row = parsed[1]
    if row[0] != mag_id:
        raise HandoffError(
            f"{handoff}: {path} claims QC for {row[0]!r} but belongs to {mag_id!r}"
        )
    if not row[1].strip() or not row[2].strip():
        raise HandoffError(f"{handoff}: {path}: completeness/contamination are empty")
    return row[1], row[2]


def _read_taxonomy_summary(handoff: str, sample_id: str) -> Dict[str, str]:
    """mag_id -> classification from the normalized GTDB-Tk summary.

    The summary is the layout convention
    taxonomy/<sample>/gtdbtk.ar122.summary.tsv keyed by user_genome (the
    canonical mag_id). Rows follow the normalizer's rule, so a missing
    classification for a registered MAG is a handoff contradiction, not an
    absence.
    """
    rel = TAXONOMY_SUMMARY_REL.format(sample=sample_id)
    path = os.path.join(handoff, rel)
    try:
        with open(path, newline="", encoding="utf-8") as fh:
            parsed = list(csv.reader(fh, delimiter="\t"))
    except (OSError, csv.Error) as exc:
        raise HandoffError(f"{handoff}: cannot read {path}: {exc}") from exc
    if not parsed:
        raise HandoffError(f"{handoff}: {path}: taxonomy summary is empty")
    header = parsed[0]
    if "user_genome" not in header or "classification" not in header:
        raise HandoffError(
            f"{handoff}: {path} lacks the normalized taxonomy summary columns "
            f"user_genome and classification"
        )
    ui, ci = header.index("user_genome"), header.index("classification")
    mapping: Dict[str, str] = {}
    for line_no, fields in enumerate(parsed[1:], start=2):
        if len(fields) < len(header):
            raise HandoffError(
                f"{handoff}: {path}: row {line_no} has {len(fields)} fields but "
                f"the header has {len(header)}"
            )
        key = fields[ui]
        if key in mapping and mapping[key] != fields[ci]:
            raise HandoffError(
                f"{handoff}: {path}: user_genome {key!r} appears with two "
                f"different classifications"
            )
        mapping[key] = fields[ci]
    return mapping


def _taxonomy_metadata(data: dict, handoff: str, sample_id: str) -> Dict[str, str]:
    """The taxonomy metadata fields, merged from the v1.1 manifest block and
    the taxonomy_metadata.yml the normalizer leaves beside the summary.

    When both declare a field they must agree; a contradiction is a normalizer
    change the parent refuses to register silently. Unknown keys are refused.
    """
    block = data.get("taxonomy")
    if block is not None and not isinstance(block, dict):
        raise HandoffError(f"{handoff}: run_manifest.yml taxonomy must be a mapping")
    block = block or {}

    yml_path = os.path.join(handoff, TAXONOMY_METADATA_REL.format(sample=sample_id))
    yml: dict = {}
    if os.path.isfile(yml_path):
        try:
            with open(yml_path, encoding="utf-8") as fh:
                loaded = yaml.safe_load(fh)
        except (OSError, yaml.YAMLError) as exc:
            raise HandoffError(f"{handoff}: cannot read {yml_path}: {exc}") from exc
        if not isinstance(loaded, dict):
            raise HandoffError(f"{handoff}: {yml_path} must be a YAML mapping")
        yml = loaded

    merged: Dict[str, str] = {}
    for source, label in ((block, "run_manifest.yml taxonomy"), (yml, "taxonomy_metadata.yml")):
        unknown = sorted(set(source) - set(TAXONOMY_METADATA_FIELDS))
        if unknown:
            raise HandoffError(
                f"{handoff}: {label} carries fields outside the normalized MAG "
                f"taxonomy metadata: {unknown}"
            )
    for field in TAXONOMY_METADATA_FIELDS:
        bv, yv = block.get(field), yml.get(field)
        if bv is not None and yv is not None and str(bv) != str(yv):
            raise HandoffError(
                f"{handoff}: taxonomy metadata disagreement for {field!r}: "
                f"run_manifest declares {bv!r}, taxonomy_metadata.yml declares "
                f"{yv!r}"
            )
        value = bv if bv is not None else yv
        merged[field] = value if isinstance(value, str) and value.strip() else ""
    return merged


def _validate_mag_entry(handoff: str, genome_id: str, sample_id: str,
                        entry: Mapping) -> None:
    """One mags entry: the identity claims it may and may not make."""
    ctx = f"{handoff}: mags entry {entry!r}"

    if entry.get("genome_id") is not None and entry.get("genome_id") != genome_id:
        raise HandoffError(
            f"{ctx}: the adapter's mag.genome_id ({entry.get('genome_id')!r}) "
            f"cannot replace the parent genome identity {genome_id!r}; parent "
            f"genome_id comes only from the workflow id-manifest"
        )
    entry_sample = entry.get("sample_id")
    if entry_sample != sample_id:
        raise HandoffError(
            f"{ctx}: declares sample {entry_sample!r} but the handoff's "
            f"registered sample is {sample_id!r} — identity is ambiguous"
        )
    if not isinstance(entry.get("mag_id"), str) or not entry["mag_id"].strip():
        raise HandoffError(f"{ctx}: no mag_id — nothing to register")
    fasta = entry.get("fasta")
    if not isinstance(fasta, str) or not fasta.strip():
        raise HandoffError(f"{ctx}: no fasta — a MAG cannot register without its bin")
    _validate_relative(handoff, fasta, f"fasta of {entry['mag_id']}")


def _rows_for_handoff(handoff: str, genome_id: str, sample_id: str,
                      data: dict, assembler: str) -> List[Dict[str, object]]:
    """Validate one handoff's mags + evidence and build its canonical rows."""
    sample = sample_id
    mags = data.get("mags")
    if not isinstance(mags, list):
        raise HandoffError(
            f"{handoff}: run_manifest.yml mags must be a list (got {mags!r})"
        )

    for entry in mags:
        if not isinstance(entry, dict):
            raise HandoffError(f"{handoff}: a mags entry must be a mapping, got {entry!r}")
        _validate_mag_entry(handoff, genome_id, sample, entry)

    # A zero-MAG handoff is a validated zero (C-ABS): the stage ran and found
    # nothing recoverable. Its sample contributes no rows, but it is still a
    # registered handoff — it must not fabricate a MAG. The assembly is only
    # required when there is something to register (rows need source_assembly).
    if not mags:
        return []

    source_assembly = _validate_relative(
        handoff,
        ASSEMBLY_REL.format(sample=sample),
        "source assembly",
    )

    taxonomy_block = data.get("taxonomy")
    if taxonomy_block is not None and not isinstance(taxonomy_block, dict):
        raise HandoffError(f"{handoff}: run_manifest.yml taxonomy must be a mapping")
    taxonomy_ran = isinstance(taxonomy_block, dict)
    if taxonomy_ran:
        _validate_relative(handoff, TAXONOMY_SUMMARY_REL.format(sample=sample),
                           "taxonomy summary")
        summary = _read_taxonomy_summary(handoff, sample)
        metadata = _taxonomy_metadata(data, handoff, sample)
    else:
        summary, metadata = {}, {}

    pipeline_version = data["pipeline_version"]
    run_id = data["run_id"]

    rows: List[Dict[str, object]] = []
    for entry in mags:
        mag_id = entry["mag_id"]
        qc = _read_qc(handoff, sample, mag_id)

        classification = ""
        if taxonomy_ran:
            if mag_id not in summary:
                raise HandoffError(
                    f"{handoff}: taxonomy ran but the normalized summary has no "
                    f"classification for {mag_id!r} — the handoff is inconsistent"
                )
            classification = summary[mag_id]

        row: Dict[str, object] = {
            "genome_id": genome_id,
            "sample_id": sample,
            "mag_id": mag_id,
            "bin_fasta": os.path.normpath(entry["fasta"]),
            "source_assembly": source_assembly,
            "pipeline": PIPELINE,
            "pipeline_version": pipeline_version,
            "binner": (entry.get("binner") or "").strip(),
            "assembler": assembler,
            "run_id": run_id,
            "native_bin_id": (entry.get("native_bin_id") or "").strip(),
            "completeness": qc[0] if qc else "",
            "contamination": qc[1] if qc else "",
            "binqc_status": "" if qc else SKIPPED,
            "mag_qc_status": QC_ASSESSED if qc else QC_UNASSESSED,
            "classification": classification,
            "taxonomy_status": "" if taxonomy_ran else SKIPPED,
            "taxonomy_framework": metadata.get("framework", ""),
            "taxonomy_tool": metadata.get("tool", ""),
            "taxonomy_database": metadata.get("database", ""),
            "taxonomy_database_release": metadata.get("database_release", ""),
            "taxonomy_marker_set": metadata.get("marker_set", ""),
            "taxonomy_tool_version": "",
        }
        rows.append(row)
    return rows


def _collect_rows(handoffs_dir: str, ids: Optional[Dict[str, str]],
                  assembler: str) -> List[Dict[str, object]]:
    """Walk every staged handoff once, validating fully before any write, and
    return the canonical rows plus the canonical (genome_id, mag_id) keys."""
    handoffs = _handoff_dirs(handoffs_dir)
    if not handoffs:
        raise HandoffError(
            f"{handoffs_dir}: no handoff directories found — nothing to register"
        )

    rows: List[Dict[str, object]] = []
    seen = set()

    for handoff in handoffs:
        staged_name = os.path.basename(handoff)
        if ids is None:
            genome_id = None  # resolved from the handoff itself below
        else:
            genome_id = ids.get(staged_name)
            if genome_id is None:
                raise HandoffError(
                    f"{handoff}: handoff is not listed in the genome-id manifest; "
                    f"workflow meta is the only authorized genome identity. "
                    f"Known staged names: {sorted(ids)}"
                )

        data = _read_run_manifest(handoff)
        _check_manifest_version(data, handoff)
        if data.get("pipeline") != PIPELINE:
            raise HandoffError(
                f"{handoff}: run_manifest declares pipeline {data.get('pipeline')!r}, "
                f"not {PIPELINE!r} — this is not a MAG05 normalized handoff"
            )
        for required in ("pipeline_version", "run_id"):
            value = data.get(required)
            if not isinstance(value, str) or not value.strip():
                raise HandoffError(
                    f"{handoff}: run_manifest must declare a non-empty {required!r}"
                )
        sample_id = _single_sample(data, handoff)
        if genome_id is None:
            genome_id = sample_id  # CLI/standalone: the handoff's own identity
        elif genome_id != sample_id:
            raise HandoffError(
                f"{handoff}: manifest genome_id {genome_id!r} disagrees with the "
                f"handoff's registered sample {sample_id!r} — identity is ambiguous"
            )

        for row in _rows_for_handoff(handoff, genome_id, sample_id, data, assembler):
            key = (row["genome_id"], row["mag_id"])
            if key in seen:
                raise HandoffError(
                    f"{handoff}: duplicate (genome_id, mag_id) key {key!r}; one "
                    f"MAG is registered exactly once across the whole table"
                )
            seen.add(key)
            rows.append(row)

    return rows


def register(handoffs_dir: str, id_manifest_path: Optional[str],
             output_dir: str, assembler: str = "") -> None:
    """Write results/canonical/mag_table.tsv from every validated handoff.

    A handoff with zero MAGs is a validated zero: it contributes no rows but
    still counts as a registered handoff, so when nothing was recovered the
    table is written header-only (C-ABS) rather than absent. Validation is
    all-or-nothing — one malformed handoff leaves no partially-built table.
    """
    ids = load_id_manifest(id_manifest_path) if id_manifest_path else None
    rows = _collect_rows(handoffs_dir, ids, (assembler or "").strip())

    os.makedirs(output_dir, exist_ok=True)
    write_canonical(
        pd.DataFrame(rows, columns=list(COLUMNS)),
        os.path.join(output_dir, "mag_table.tsv"),
        sort_by=["genome_id", "mag_id"],
        stamp_run_id=False,
    )


def main():
    ap = argparse.ArgumentParser(
        description="Register MAG05 recovered bins as the canonical MAG table.")
    ap.add_argument("--handoffs-dir", required=True,
                    help="Staged per-genome MAG05 normalized handoff "
                         "directories (each its own run_manifest.yml + "
                         "assembly/bins/qc/taxonomy).")
    ap.add_argument("--id-manifest", default=None,
                    help="TSV of genome_id<TAB>staged_filename written by the "
                         "Nextflow layer from each channel's meta map. When "
                         "given, genome identity comes from meta, never from a "
                         "filename.")
    ap.add_argument("--assembler", default=None,
                    help="Parent MAG05 assembler choice (the parent seam). "
                         "Left empty when the parent did not declare one; "
                         "never inferred from filenames or outputs.")
    ap.add_argument("--output-dir", default="canonical",
                    help="Where mag_table.tsv is written.")
    args = ap.parse_args()

    register(args.handoffs_dir, args.id_manifest, args.output_dir, args.assembler)


if __name__ == "__main__":
    main()