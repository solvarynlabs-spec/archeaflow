#!/usr/bin/env python3
"""
build_taxprofiler_table.py — registers TaxProfiler read-level taxonomic
profiles as canonical tables (Stage 2I).

This is the bridge between the adapter boundary and the canonical layer for
the taxprofiler adapter. It reads the normalized handoff
ADAPTER_RESULT_CONSUMER transports from a SUCCESS nf-core/taxprofiler
envelope — a directory whose run_manifest.yml (manifest_version "1.1")
declares the run, its databases, its per-sample stage states, and its
per-profile records files — and projects:

    canonical/taxonomic_profile_table.tsv    one row per
                                             (genome_id, tool, db_name,
                                             taxon_id) — the transcribed
                                             native counts
    canonical/taxonomic_profile_status.tsv   one row per
                                             (genome_id, tool, db_name) —
                                             the stage-level outcome

Both follow builder_common conventions:

  - identity is never guessed: genome_id comes from the id-manifest written
    by the Nextflow layer (meta-authoritative) and must agree with the
    sample the handoff itself declares. The records files carry a
    sample_id column; a handoff only ever contributes the rows of the
    sample its manifest declares, and a row claiming a different sample is
    a loud error, never a silent cross-sample leak.
  - canonical registration requires manifest_version "1.1" and pipeline
    nf-core/taxprofiler: anything else is refused rather than registered
    under unknown semantics.
  - counts are transcribed verbatim. taxon_id/count come from the
    handoff's records files unchanged; count_semantics is the closed
    vocabulary the handoff declares (classified_reads for Kraken2,
    estimated_reads for Bracken). A relative abundance is never accepted
    as an integer count and no count is recomputed here.
  - status vocabulary is closed: SUCCESS, NO_HITS, SKIPPED. FAILED is
    deliberately absent: a failed child execution never passes the
    dispatch gate, so it never reaches canonical registration — a FAILED
    row here would fabricate a canonical record the parent never validated.
  - source_file is the handoff-relative evidence copy of the native
    taxpasta table; the file must exist on disk inside the handoff. Every
    path that lands in the table is handoff-relative and verified to
    resolve inside it; absolute paths are loud errors, never transcribed.
  - output is deterministic and idempotent: the profile table key
    (genome_id, tool, db_name, taxon_id) and the status table key
    (genome_id, tool, db_name) are unique across the whole table.

Usage:
    python build_taxprofiler_table.py \\
        --handoffs-dir taxprofiler_handoffs \\
        --id-manifest $ids \\
        --output-dir canonical

Directory layout: handoffs-dir holds one copied normalized root per
registered sample (each staged under its id-manifest name
``<sample_id>.taxprofiler``), each with run_manifest.yml, profiles/ and
evidence/ trees.
"""

import argparse
import csv
import glob
import os
import sys
from typing import Dict, List, Mapping, Optional

import pandas as pd

from builder_common import load_id_manifest, write_canonical

MANIFEST_VERSION = "1.1"
PIPELINE = "nf-core/taxprofiler"

PROFILE_COLUMNS = (
    "genome_id", "sample_id", "tool", "db_name", "taxon_id", "count",
    "count_semantics", "pipeline", "pipeline_version", "run_id",
    "source_file", "profile_status",
)
STATUS_COLUMNS = (
    "genome_id", "sample_id", "tool", "db_name", "status", "taxa_count",
    "total_count", "count_semantics", "pipeline", "pipeline_version",
    "run_id",
)

PROFILE_REQUIRED = frozenset(PROFILE_COLUMNS[:6])
STATUS_REQUIRED = frozenset(STATUS_COLUMNS[:5])

STATUS_VOCABULARY = ("SUCCESS", "NO_HITS", "SKIPPED")

COUNT_SEMANTICS_VOCABULARY = ("classified_reads", "estimated_reads")


class HandoffError(Exception):
    """A handoff violates the TaxProfiler contract; the canonical build stops."""


def _handoff_dirs(handoffs_dir: str) -> List[str]:
    return sorted(m for m in glob.glob(os.path.join(handoffs_dir, "*"))
                  if os.path.isdir(m))


def _read_run_manifest(handoff: str) -> dict:
    path = os.path.join(handoff, "run_manifest.yml")
    if not os.path.isfile(path):
        raise HandoffError(f"{handoff}: no run_manifest.yml in the normalized handoff")
    try:
        import yaml

        with open(path, encoding="utf-8") as fh:
            data = yaml.safe_load(fh)
    except (OSError, ImportError) as exc:
        raise HandoffError(f"{handoff}: cannot read run_manifest.yml: {exc}") from exc
    if not isinstance(data, dict):
        raise HandoffError(f"{handoff}: run_manifest.yml must be a YAML mapping")
    return data


def _check_manifest(data: dict, handoff: str) -> str:
    declared = data.get("manifest_version")
    if str(declared) != MANIFEST_VERSION:
        raise HandoffError(
            f"{handoff}: run_manifest must declare manifest_version "
            f"{MANIFEST_VERSION!r} (got {declared!r})"
        )
    if data.get("pipeline") != PIPELINE:
        raise HandoffError(
            f"{handoff}: run_manifest declares pipeline "
            f"{data.get('pipeline')!r}, expected {PIPELINE!r}"
        )
    for key in ("pipeline_version", "run_id"):
        value = data.get(key)
        if not isinstance(value, str) or not value.strip():
            raise HandoffError(
                f"{handoff}: run_manifest must declare a non-empty {key!r}"
            )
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


def _check_relative(handoff: str, rel: str, purpose: str) -> str:
    if os.path.isabs(rel):
        raise HandoffError(
            f"{handoff}: {purpose} must be handoff-relative, got an absolute "
            f"path {rel!r}"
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


def _read_records(handoff: str, sample_id: str, rel: str) -> List[Dict[str, str]]:
    """The handoff's records rows for ONE declared sample.

    Rows carry a sample_id column; a row claiming a different sample is a
    cross-sample leak and a loud error. Zero-count rows are transcribed
    verbatim (native cells); the status table carries the NO_HITS outcome.
    """
    path = os.path.join(handoff, rel)
    try:
        with open(path, newline="", encoding="utf-8") as fh:
            reader = csv.DictReader(fh, delimiter="\t")
            header = reader.fieldnames
            rows = list(reader)
    except (OSError, csv.Error) as exc:
        raise HandoffError(f"{handoff}: cannot read {path}: {exc}") from exc
    # A records file with a header and no data rows is a validated zero (the
    # sample had no hits at this profile), not a missing or malformed file.
    # Only a file that carries no header at all is an error.
    if not header:
        raise HandoffError(f"{handoff}: {path} is empty (no header) — malformed records file")

    required = ("sample_id", "tool", "db_name", "taxon_id", "count", "count_semantics")
    missing = [column for column in required if column not in header]
    if missing:
        raise HandoffError(f"{handoff}: {path} lacks required column(s): {missing}")

    for row in rows:
        if None in row or any(row.get(column) is None for column in header):
            raise HandoffError(
                f"{handoff}: {path} carries a row whose cell count disagrees "
                "with its header — malformed records file"
            )
        if row["sample_id"] != sample_id:
            raise HandoffError(
                f"{handoff}: {path} row claims sample {row['sample_id']!r} but the "
                f"handoff declares {sample_id!r} — cross-sample leak, refusing to "
                "register"
            )
    return rows


def build(
    handoffs_dir: str,
    id_manifest: Optional[Dict[str, str]] = None,
) -> Dict[str, "object"]:
    """Project every transported handoff into the two canonical tables."""
    dirs = _handoff_dirs(handoffs_dir)
    if not dirs:
        raise ValueError(
            f"No taxprofiler handoff directories found under {handoffs_dir!r}; "
            "a builder invocation with no handoffs is a wiring error (the "
            "module only invokes this builder when handoffs exist)"
        )

    profile_rows: List[Dict[str, str]] = []
    status_rows: List[Dict[str, str]] = []
    profile_keys: List[tuple] = []
    status_keys: List[tuple] = []

    for handoff in dirs:
        data = _read_run_manifest(handoff)
        sample_id = _check_manifest(data, handoff)

        staged_name = os.path.basename(handoff)
        if id_manifest is not None:
            genome_id = id_manifest.get(staged_name)
            if genome_id is None:
                raise HandoffError(
                    f"Staged taxprofiler handoff {staged_name!r} is not listed in "
                    f"the genome-id manifest. Refusing to guess its genome_id "
                    f"from a directory name. Known: {sorted(id_manifest)}"
                )
        else:
            genome_id = sample_id
        if genome_id != sample_id:
            raise HandoffError(
                f"{handoff}: the handoff declares sample {sample_id!r} but the "
                f"id-manifest resolves {staged_name!r} to genome_id {genome_id!r} "
                "— identity is ambiguous"
            )

        run_id = data["run_id"]
        pipeline_version = data["pipeline_version"]
        stages = (data["samples"][0].get("stages") or {})
        for stage, state in sorted(stages.items()):
            if state not in STATUS_VOCABULARY:
                raise HandoffError(
                    f"{handoff}: stage {stage!r} carries invalid state {state!r}; "
                    f"vocabulary is {sorted(STATUS_VOCABULARY)}"
                )

        profiles = data.get("profiles")
        if not isinstance(profiles, list) or not profiles:
            raise HandoffError(
                f"{handoff}: run_manifest.yml must declare a non-empty profiles "
                "list; a run whose profiles were never standardised is never "
                "silently emptied"
            )

        for profile in profiles:
            if not isinstance(profile, dict):
                raise HandoffError(f"{handoff}: profiles entry is not a mapping")
            tool = profile.get("tool", "")
            db_name = profile.get("db_name", "")
            if not tool or not db_name:
                raise HandoffError(
                    f"{handoff}: profiles entry missing tool/db_name: {profile!r}"
                )
            semantics = profile.get("count_semantics", "")
            if semantics not in COUNT_SEMANTICS_VOCABULARY:
                raise HandoffError(
                    f"{handoff}: profile {tool}__{db_name} declares unknown "
                    f"count_semantics {semantics!r}; vocabulary is "
                    f"{sorted(COUNT_SEMANTICS_VOCABULARY)}"
                )
            records_rel = _check_relative(
                handoff, str(profile.get("records", "")), "records"
            )
            rows = _read_records(handoff, sample_id, records_rel)

            # Stage-level outcome for this (tool, db_name): the manifest's
            # per-tool stages apply to every db of that tool. A tool with no
            # stage entry is SKIPPED (explicit, never silent).
            stage_state = stages.get(tool, "SKIPPED")

            taxa = {row["taxon_id"] for row in rows if row["taxon_id"]}
            total = sum(int(float(row["count"])) for row in rows if row["count"] != "")
            derived = "SKIPPED" if stage_state == "SKIPPED" else (
                "SUCCESS" if total > 0 else "NO_HITS"
            )
            if stage_state != "SKIPPED" and derived != stage_state:
                raise HandoffError(
                    f"{handoff}: profile {tool}__{db_name} stage state "
                    f"{stage_state!r} contradicts the transcribed evidence "
                    f"({derived!r}); the manifest and the records disagree"
                )

            for row in rows:
                key = (genome_id, tool, db_name, row["taxon_id"])
                if key in profile_keys:
                    raise HandoffError(
                        f"{handoff}: duplicate profile row for {key}"
                    )
                profile_keys.append(key)
                profile_rows.append(
                    {
                        "genome_id": genome_id,
                        "sample_id": sample_id,
                        "tool": tool,
                        "db_name": db_name,
                        "taxon_id": row["taxon_id"],
                        "count": row["count"],
                        "count_semantics": row["count_semantics"],
                        "pipeline": PIPELINE,
                        "pipeline_version": pipeline_version,
                        "run_id": run_id,
                        "source_file": _check_relative(
                            handoff, row.get("source_file", ""), "source_file"
                        ),
                        "profile_status": derived,
                    }
                )

            status_key = (genome_id, tool, db_name)
            if status_key in status_keys:
                raise HandoffError(
                    f"{handoff}: duplicate status row for {status_key}"
                )
            status_keys.append(status_key)
            status_rows.append(
                {
                    "genome_id": genome_id,
                    "sample_id": sample_id,
                    "tool": tool,
                    "db_name": db_name,
                    "status": derived,
                    "taxa_count": len(taxa),
                    "total_count": total,
                    "count_semantics": semantics,
                    "pipeline": PIPELINE,
                    "pipeline_version": pipeline_version,
                    "run_id": run_id,
                }
            )

    return {
        "taxonomic_profile_table": profile_rows,
        "taxonomic_profile_status": status_rows,
    }


def main():
    ap = argparse.ArgumentParser(
        description="Build the canonical TAXPROFILER profile and status tables."
    )
    ap.add_argument("--handoffs-dir", required=True)
    ap.add_argument("--id-manifest", default=None,
                    help="TSV of genome_id<TAB>staged_filename, written by the "
                         "Nextflow layer from each channel's meta map. When given, "
                         "genome identity comes from meta, never from a filename.")
    ap.add_argument("--output-dir", default="canonical")
    args = ap.parse_args()

    tables = build(
        args.handoffs_dir,
        id_manifest=(load_id_manifest(args.id_manifest) if args.id_manifest else None),
    )

    os.makedirs(args.output_dir, exist_ok=True)
    write_canonical(
        pd.DataFrame(tables["taxonomic_profile_table"], columns=PROFILE_COLUMNS),
        os.path.join(args.output_dir, "taxonomic_profile_table.tsv"),
        sort_by=["genome_id", "tool", "db_name", "taxon_id"],
    )
    write_canonical(
        pd.DataFrame(tables["taxonomic_profile_status"], columns=STATUS_COLUMNS),
        os.path.join(args.output_dir, "taxonomic_profile_status.tsv"),
        sort_by=["genome_id", "tool", "db_name"],
    )


if __name__ == "__main__":
    main()
