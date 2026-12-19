#!/usr/bin/env python3
"""
build_funcscan_tables.py — registers validated normalized FUNCScan records
(AMP / ARG / BGC) as canonical feature tables.

This is the 2G-C bridge between the adapter boundary and the canonical layer.
It reads the normalized handoff ADAPTER_RESULT_CONSUMER transports from a
SUCCESS FUNCScan envelope — a directory whose run_manifest.yml describes the
run and whose functional/<sample>/<category>.records.tsv files carry the
hit rows the 2G-B normalizer produced — and projects those records into the
three canonical tables amp_table.tsv, arg_table.tsv, bgc_table.tsv
(docs/DATA_CONTRACTS.md "AMP", "ARG", "BGC").

It is a builder in the full builder_common sense:

  - identity is never guessed: genome_id comes from the id-manifest written
    by the Nextflow layer (meta-authoritative), and the manifest's genome_id
    must agree with the sample the handoff itself declares in run_manifest.
    Without a manifest (standalone/CLI/test mode) the only identity source is
    the sample_id the handoff declares — a registry-stamped value, never a
    filename-derived guess.
  - it only ever transcribes validated record cells. There is no derivation,
    no inference and no numeric coercion: numbers stay exactly as the
    normalized records wrote them. A record cell left empty by the child is
    NA (empty) in the canonical table, never fabricated.
  - it re-asserts the normalizer's per-category evidence rules so a handoff
    that was not produced by those rules cannot register malformed rows as if
    it were.
  - zero-hit and skipped stay distinct (C-ABS). A capability whose records
    file exists but has no rows is registered as a header-only table — a
    validated negative. A capability that was SKIPPED in every handoff is
    absent from the canonical directory, exactly as an annotation stage that
    never ran writes nothing.
  - only AMP/ARG/BGC records are ever accepted. A handoff carrying any other
    capability (cazyme, sulfatase, cgc, substrate) is a loud failure, not a
    skipped table: routing those through canonical registration is a later
    milestone.
  - output is deterministic and idempotent: write_canonical sorts rows and
    columns; run_id is the only value that changes between runs, and only
    when a Nextflow session id is present.

Usage:
    python build_funcscan_tables.py \\
        --handoffs-dir funcscan_handoffs \\
        --id-manifest $ids \\
        --output-dir canonical

Directory layout: handoffs-dir holds one copied normalized root per genome
(each staged under its id-manifest name), each with run_manifest.yml and the
records files its stages section references.
"""

import argparse
import csv
import glob
import os
import sys
from typing import Dict, List, Mapping, Optional

import pandas as pd
import yaml

from builder_common import load_id_manifest, write_canonical

#: Capabilities this builder registers, in the child's stable order
#: (adapters/funcscan/normalizer.py CAPABILITIES).
CAPABILITIES = ("amp", "arg", "bgc")

#: Column set of a normalized FUNCScan records file
#: (adapters/funcscan/normalizer.py RECORD_COLUMNS). Copied here because the
#: parent must not import child adapters; a records file whose header falls
#: outside this set is not a normalized FUNCScan records file.
RECORD_COLUMNS = (
    "category", "sample_id", "genome_id", "feature_id", "status", "run_id",
    "source_file", "source_row", "contig_id", "gene_id", "start", "end",
    "strand", "gene_symbol", "gene_name", "reference_database_name",
    "reference_database_version", "reference_accession",
    "analysis_software_name", "analysis_software_version", "sequence_identity",
    "coverage_percentage", "coverage_depth", "coverage_ratio",
    "resistance_mechanism", "target_id", "peptide_name", "peptide_family",
    "peptide_gene", "peptide_source", "prob_macrel", "prob_neubi",
    "prob_ampir", "prob_amplify", "evalue_hmmer", "pident", "evalue_dramp",
    "prediction_tool", "product_class", "bgc_probability", "bgc_complete",
    "bgc_length", "mibig_id", "pfam_domains", "interpro_id",
)
RECORD_COLUMNS_SET = frozenset(RECORD_COLUMNS)

#: A normalized hit row — whatever the capability — must carry these cells.
REQUIRED_ROW_CELLS = ("category", "sample_id", "genome_id", "feature_id",
                      "status", "source_file", "source_row")

#: Cells every hit row always fills. `run_id` is the child's own run stamp.
_COMMON_CELLS = {"category", "sample_id", "genome_id", "feature_id", "status",
                 "run_id", "source_file", "source_row"}

#: The cells a record of a given capability may populate. A row that fills a
#: cell belonging to a different capability contradicts the normalized
#: contract ("every record row fills only its category's columns") and is
#: rejected rather than silently trimmed.
_NON_EMPTY_BY_CAPABILITY = {
    "arg": _COMMON_CELLS | {"contig_id", "gene_id", "start", "end", "strand",
                            "gene_symbol", "gene_name",
                            "reference_database_name",
                            "reference_database_version",
                            "reference_accession", "analysis_software_name",
                            "analysis_software_version", "sequence_identity",
                            "coverage_percentage", "coverage_depth",
                            "coverage_ratio", "resistance_mechanism"},
    "amp": _COMMON_CELLS | {"contig_id", "target_id", "peptide_name",
                            "peptide_family", "peptide_gene", "peptide_source",
                            "prob_macrel", "prob_neubi", "prob_ampir",
                            "prob_amplify", "evalue_hmmer", "pident",
                            "evalue_dramp"},
    "bgc": _COMMON_CELLS | {"contig_id", "gene_id", "start", "end",
                            "prediction_tool", "product_class",
                            "bgc_probability", "bgc_complete", "bgc_length",
                            "mibig_id", "pfam_domains", "interpro_id"},
}

#: The normalizer's evidence rules, re-asserted here so registration refuses a
#: hit row the child's own rules would never emit.
_EVIDENCE_BY_CAPABILITY = {
    "arg": ("gene_symbol", "gene_name", "reference_accession"),
    "amp": ("prob_macrel", "prob_neubi", "prob_ampir", "prob_amplify",
            "evalue_hmmer"),
    "bgc": ("prediction_tool", "contig_id", "product_class"),
}
#: Cells a hit row must carry in addition to its evidence (per capability).
#: product_class is deliberately NOT required for bgc: real comBGC rows
#: (deepBGC predictions) legitimately carry no class, and the normalized row
#: passes the child's value through unmodified (never fabricated).
_EXTRA_REQUIRED_CELLS = {
    "amp": ("contig_id",),
    "bgc": ("prediction_tool", "contig_id"),
    "arg": (),
}

#: Record rows carry only "detected"; a row emitting any other status is a
#: child change the parent refuses to register silently.
DETECTED = "detected"

#: Provenance labels. The parent has no bin/parsers/<name>.py for FUNCScan
#: output — the native summaries are shaped by the child's normalizer (2G-B),
#: so the parser identity names that normalizer, and source_tool names the
#: pipeline that produced the summaries (matching the parent convention
#: source_tool = Prodigal, parser = bin/parsers/prodigal.py).
SOURCE_TOOL = "nf-core/funcscan"
PARSER = "funcscan.normalizer"
PARSER_VERSION = "1.0"
ADAPTER = "funcscan"

ADAPTER_PROVENANCE_TAIL = ("adapter", "pipeline", "pipeline_version",
                           "adapter_run_id", "source_file", "source_row",
                           "normalized_records_file",
                           "source_tool", "parser", "parser_version")

#: The three canonical tables: {capability: (filename, columns)}. Columns
#: follow the mapping in docs/DATA_CONTRACTS.md "FUNCSCAN": identity, the
#: capability's transcribed cells, adapter provenance tail, and the run_id
#: stamp write_canonical appends last.
CAPABILITY_TABLES = {
    "arg": ("arg_table.tsv", (
        ["genome_id", "sample_id", "feature_id", "category", "status",
         "contig_id", "gene_id", "start", "end", "strand", "gene_symbol",
         "gene_name", "reference_database_name", "reference_database_version",
         "reference_accession", "resistance_mechanism",
         "analysis_software_name", "analysis_software_version",
         "sequence_identity", "coverage_percentage", "coverage_depth",
         "coverage_ratio"]
        + list(ADAPTER_PROVENANCE_TAIL))),
    "amp": ("amp_table.tsv", (
        ["genome_id", "sample_id", "feature_id", "category", "status",
         "contig_id", "target_id", "peptide_name", "peptide_family",
         "peptide_gene", "peptide_source", "prob_macrel", "prob_neubi",
         "prob_ampir", "prob_amplify", "evalue_hmmer", "pident",
         "evalue_dramp"]
        + list(ADAPTER_PROVENANCE_TAIL))),
    "bgc": ("bgc_table.tsv", (
        ["genome_id", "sample_id", "feature_id", "category", "status",
         "contig_id", "gene_id", "product_class", "prediction_tool", "start",
         "end", "bgc_probability", "bgc_complete", "bgc_length", "mibig_id",
         "pfam_domains", "interpro_id"]
        + list(ADAPTER_PROVENANCE_TAIL))),
}

#: Record cells transcribed verbatim into the canonical row for each
#: capability. Column order is CAPABILITY_TABLES; cells absent from this map
#: stay NA (empty), and no cell outside it is ever filled.
_DIRECT_CELLS_BY_CAPABILITY = {
    "arg": ("contig_id", "gene_id", "start", "end", "strand", "gene_symbol",
            "gene_name", "reference_database_name",
            "reference_database_version", "reference_accession",
            "resistance_mechanism", "analysis_software_name",
            "analysis_software_version", "sequence_identity",
            "coverage_percentage", "coverage_depth", "coverage_ratio"),
    "amp": ("contig_id", "target_id", "peptide_name", "peptide_family",
            "peptide_gene", "peptide_source", "prob_macrel", "prob_neubi",
            "prob_ampir", "prob_amplify", "evalue_hmmer", "pident",
            "evalue_dramp"),
    "bgc": ("contig_id", "gene_id", "product_class", "prediction_tool",
            "start", "end", "bgc_probability", "bgc_complete", "bgc_length",
            "mibig_id", "pfam_domains", "interpro_id"),
}


class HandoffError(Exception):
    """A handoff violates the 2G-C contract; the canonical build stops."""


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


def _single_sample(data: dict, handoff: str) -> str:
    """The one sample_id a FUNCScan handoff may carry (execution covers one
    assembly at a time; normalization is explicitly single-sample)."""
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


def _read_records(handoff: str, category: str, stage: dict) -> List[Mapping[str, str]]:
    """Read one capability's records file, validated as a whole.

    The records path comes from the run_manifest's stages section — the
    identity of the file is the declaration, not a filesystem pattern. The
    file must sit inside the handoff and carry the normalized header.
    """
    records_rel = stage.get("records")
    if not isinstance(records_rel, str) or not records_rel.strip():
        raise HandoffError(
            f"{handoff}: capability {category!r} ran (state {stage.get('state')!r}) "
            f"but declares no records file"
        )
    resolved = os.path.normpath(os.path.join(handoff, records_rel))
    if not resolved.startswith(os.path.normpath(handoff) + os.sep):
        raise HandoffError(
            f"{handoff}: records path {records_rel!r} escapes the handoff directory"
        )
    if not os.path.isfile(resolved):
        raise HandoffError(f"{handoff}: declared records file does not exist: {resolved}")

    # Exact-width read: the child writes one fixed header and every row with
    # exactly that many fields. DictReader would silently pad short rows with
    # None values and shove surplus fields under a None key; neither shape is
    # a valid normalized records file, and both were seen smuggling through.
    try:
        with open(resolved, newline="", encoding="utf-8") as fh:
            parsed = list(csv.reader(fh, delimiter="\t"))
    except (OSError, csv.Error) as exc:
        raise HandoffError(f"{handoff}: cannot read {resolved}: {exc}") from exc

    if not parsed:
        raise HandoffError(f"{handoff}: {resolved}: records file is empty")
    header = parsed[0]
    unknown = [c for c in header if c not in RECORD_COLUMNS_SET]
    if unknown:
        raise HandoffError(
            f"{handoff}: {resolved} carries columns outside the normalized "
            f"FUNCScan record schema: {unknown}"
        )
    for required in REQUIRED_ROW_CELLS:
        if required not in header:
            raise HandoffError(
                f"{handoff}: {resolved} lacks required record column {required!r}"
            )
    for line_no, fields in enumerate(parsed[1:], start=2):
        if len(fields) != len(header):
            raise HandoffError(
                f"{handoff}: {resolved}: row {line_no} has {len(fields)} fields "
                f"but the normalized header has {len(header)} — a records file "
                f"not written by the child's fixed-width writer"
            )
    return [dict(zip(header, fields)) for fields in parsed[1:]
            if not (len(fields) == 1 and fields[0] == "")]


def _check_record(handoff: str, path: str, row: Mapping[str, str],
                  category: str, sample_id: str) -> None:
    """One normalized hit row, fully validated before it can register."""
    ctx = f"{handoff}: {path}:{row.get('source_row', '?')}"

    if row.get("category") != category:
        raise HandoffError(
            f"{ctx}: row category {row.get('category')!r} does not match the "
            f"records file category {category!r}"
        )
    if row.get("sample_id") != sample_id:
        raise HandoffError(
            f"{ctx}: normalized row claims sample {row.get('sample_id')!r} but "
            f"the handoff's registered sample is {sample_id!r}"
        )
    if row.get("genome_id") != sample_id:
        raise HandoffError(
            f"{ctx}: normalized row genome_id {row.get('genome_id')!r} does not "
            f"match the registered sample {sample_id!r}"
        )
    if row.get("status") != DETECTED:
        raise HandoffError(
            f"{ctx}: hit row status {row.get('status')!r} is not {DETECTED!r}"
        )
    if not row.get("feature_id"):
        raise HandoffError(f"{ctx}: row has no feature_id — nothing to register")

    extra = [cell for cell, value in row.items()
             if value is not None and value != ""
             and cell not in _NON_EMPTY_BY_CAPABILITY[category]]
    if extra:
        raise HandoffError(
            f"{ctx}: row fills cells belonging to a different capability: "
            f"{sorted(extra)}. The normalized contract requires every record "
            f"row to fill only its own category's cells."
        )

    evidence = _EVIDENCE_BY_CAPABILITY[category]
    if not any(row.get(cell, "").strip() for cell in evidence):
        raise HandoffError(
            f"{ctx}: {category} row carries no evidence — none of {evidence} "
            f"present; the handoff contradicts the child's own evidence rule"
        )
    for cell in _EXTRA_REQUIRED_CELLS[category]:
        if not row.get(cell, "").strip():
            raise HandoffError(f"{ctx}: {category} row is missing required {cell!r}")


def _rows_for_capability(category: str, entries: list,
                         records_files: list) -> List[Dict[str, object]]:
    """Transcribe every validated hit row of one capability into canonical rows.

    ``entries`` pairs (genome_id, sample_id, handoff, records_rows,
    pipeline_version, run_id, records_rel) with parallel ``records_files``
    (the resolved records file per entry) — see _collect_handoffs.
    """
    rows: List[Dict[str, object]] = []
    direct_cells = _DIRECT_CELLS_BY_CAPABILITY[category]
    for entry, records_file in zip(entries, records_files):
        (genome_id, sample_id, handoff, records_rows,
         pipeline_version, run_id, records_rel) = entry
        for record in records_rows:
            _check_record(handoff, records_file, record, category, sample_id)
            row: Dict[str, object] = {
                "genome_id": genome_id,
                "sample_id": sample_id,
                "feature_id": record.get("feature_id", ""),
                "category": category,
                "status": record.get("status", ""),
                "adapter": ADAPTER,
                "pipeline": "nf-core/funcscan",
                "pipeline_version": pipeline_version,
                "adapter_run_id": run_id,
                "source_file": record.get("source_file", ""),
                "source_row": record.get("source_row", ""),
                "normalized_records_file": records_rel,
                "source_tool": SOURCE_TOOL,
                "parser": PARSER,
                "parser_version": PARSER_VERSION,
            }
            for cell in direct_cells:
                row[cell] = record.get(cell, "")
            rows.append(row)
    return rows


def _collect_handoffs(handoffs_dir: str,
                      ids: Optional[Dict[str, str]]):
    """Walk the staged handoffs once and return, per capability, the validated
    entries feeding registration.

    Returns {capability: (entries, records_files)} where each entry is
    (genome_id, sample_id, handoff, records_rows, pipeline_version, run_id,
    records_rel). The manifest/handoff identity cross-check lives here: the
    manifest's genome_id must equal the sample_id the handoff declares.
    """
    handoffs = _handoff_dirs(handoffs_dir)
    if not handoffs:
        raise HandoffError(
            f"{handoffs_dir}: no handoff directories found — nothing to register"
        )

    collected = {c: ([], []) for c in CAPABILITIES}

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
        if data.get("pipeline") != "nf-core/funcscan":
            raise HandoffError(
                f"{handoff}: run_manifest declares pipeline {data.get('pipeline')!r}, "
                f"not nf-core/funcscan — this is not a FUNCScan normalized handoff"
            )
        for required in ("pipeline_version", "run_id"):
            value = data.get(required)
            if not isinstance(value, str) or not value.strip():
                raise HandoffError(
                    f"{handoff}: run_manifest must declare a non-empty {required!r}"
                )
        sample_id = _single_sample(data, handoff)
        if genome_id is None:
            genome_id = sample_id  # CLI/standalone mode: the handoff's own identity
        elif genome_id != sample_id:
            raise HandoffError(
                f"{handoff}: manifest genome_id {genome_id!r} disagrees with the "
                f"handoff's registered sample {sample_id!r} — identity is ambiguous"
            )

        stages = data.get("stages")
        if not isinstance(stages, dict):
            raise HandoffError(f"{handoff}: run_manifest.yml stages must be a mapping")

        unknown = sorted(set(stages) - set(CAPABILITIES))
        if unknown:
            raise HandoffError(
                f"{handoff}: run_manifest declares capability/ies {unknown} outside "
                f"AMP/ARG/BGC. FUNCScan canonical registration is scoped to "
                f"amp/arg/bgc only (2G-C); CAZyme/sulfatase/CGC/substrate "
                f"routing is a later milestone and is refused here."
            )

        for category in CAPABILITIES:
            stage = stages.get(category)
            if not isinstance(stage, dict):
                raise HandoffError(
                    f"{handoff}: stages.{category} must be a mapping, got {stage!r}"
                )
            state = stage.get("state")
            if state == "SKIPPED":
                continue  # this capability never ran for this sample (AF-6)
            if state not in ("SUCCESS", "NO_HITS"):
                raise HandoffError(
                    f"{handoff}: stages.{category} has unexpected state {state!r}"
                )
            rows = _read_records(handoff, category, stage)
            records_rel = stage["records"]
            pipeline_version = data["pipeline_version"]
            run_id = data["run_id"]
            entries, files = collected[category]
            entries.append((
                genome_id, sample_id, handoff, rows,
                pipeline_version, run_id, records_rel
            ))
            files.append(os.path.join(handoff, records_rel))

    return collected


def _frame(rows: List[Dict[str, object]], columns: List[str]) -> pd.DataFrame:
    return pd.DataFrame(rows, columns=columns)


def register(handoffs_dir: str, id_manifest_path: Optional[str],
             output_dir: str) -> None:
    """Project every handoff into amp_table.tsv / arg_table.tsv / bgc_table.tsv.

    A capability present in at least one handoff always produces its table:
    all-hit, or header-only for a validated zero (C-ABS). A capability that
    ran nowhere produces no file.
    """
    ids = load_id_manifest(id_manifest_path) if id_manifest_path else None
    collected = _collect_handoffs(handoffs_dir, ids)

    # Validate every capability's rows before writing anything: registration is
    # all-or-nothing, so one malformed handoff cannot leave a partially-built
    # canonical directory that looks like a partial success.
    prepared = {}
    for category in CAPABILITIES:
        entries, files = collected[category]
        if not entries:
            continue
        prepared[category] = _rows_for_capability(category, entries, files)

    os.makedirs(output_dir, exist_ok=True)
    for category, rows in prepared.items():
        filename = CAPABILITY_TABLES[category][0]
        columns = CAPABILITY_TABLES[category][1]
        write_canonical(
            _frame(rows, columns),
            os.path.join(output_dir, filename),
            sort_by=["sample_id", "feature_id"],
        )


def main():
    ap = argparse.ArgumentParser(
        description="Register FUNCScan normalized records as canonical tables.")
    ap.add_argument("--handoffs-dir", required=True,
                    help="Staged per-genome normalized handoff directories "
                         "(each its own run_manifest.yml + records).")
    ap.add_argument("--id-manifest", default=None,
                    help="TSV of genome_id<TAB>staged_filename written by the "
                         "Nextflow layer from each channel's meta map. When "
                         "given, genome identity comes from meta, never from a "
                         "filename.")
    ap.add_argument("--output-dir", default="canonical",
                    help="Where amp_table.tsv, arg_table.tsv, bgc_table.tsv "
                         "are written.")
    args = ap.parse_args()

    register(args.handoffs_dir, args.id_manifest, args.output_dir)


if __name__ == "__main__":
    main()
