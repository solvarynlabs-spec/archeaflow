#!/usr/bin/env python3
"""Parent-side Phase 2 identity helper.

This helper is the only parent implementation of sample/submission identity
wiring.  It imports the single installed ``archeaflow_identity`` distribution
from the exact Python 3.12.4 runtime selected by the pipeline; it never imports
the source tree through ``PYTHONPATH`` and never re-implements a digest,
namespace formula, TSV schema, or validation rule.

Commands
--------
``digest-request`` hashes the exact bytes of one adapter request's staged
files and emits one JSON record per biological sample.

``finalize-submission`` aggregates those records into one submission, writes
the five canonical identity TSVs, and emits one additive identity envelope per
adapter request.

``phase3-preflight`` classifies the submitted rows as canonical or legacy using
the installed resolver, then proves that the persistent identity root is
physically separate from the Nextflow work directory and resolved pipeline
output directory, exists, and supports exclusive locking before any adapter
execution begins.

``finalize-phase3`` publishes assembly/binning identity objects, atomically
allocates attempt indices, writes the additive Phase 3 TSVs, and validates the
complete attempt lineage.
"""

from __future__ import annotations

import argparse
import csv
import datetime
import json
import os
import re
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

# Put the exact interpreter's own bin directory first so the installed console
# script is found.  The runtime ``python`` may be a symlink into a framework,
# while the console script lives beside that symlink; both locations are
# checked. This is PATH setup for the installed CLI, not a source-code import
# fallback.
_path_entries = os.environ.get("PATH", "").split(os.pathsep)
# Insert in reverse so the final PATH keeps the exact interpreter's own bin
# first: later `#!/usr/bin/env python3` subprocesses must resolve to the same
# runtime, not to the framework directory reached through a symlink.
for _bin_directory in (
    str(Path(sys.executable).resolve().parent),
    str(Path(sys.executable).parent),
):
    if _bin_directory not in _path_entries:
        _path_entries.insert(0, _bin_directory)
os.environ["PATH"] = os.pathsep.join(_path_entries)

import archeaflow_identity as af  # noqa: E402  (installed package, deliberately late)

# Phase 3 helpers are parent-owned and deliberately outside the installed
# package.  Add this script's directory so both direct execution and
# importlib-based tests resolve the same module.
_HELPER_DIR = str(Path(__file__).resolve().parent)
if _HELPER_DIR not in sys.path:
    sys.path.insert(0, _HELPER_DIR)
import phase3_identity as p3  # noqa: E402

IDENTITY_ENVELOPE_VERSION = "identity_envelope_v1"

FILE_ROLE_BY_FIELD = {
    "short_reads_1": "R1",
    "short_reads_2": "R2",
    "fasta": "FASTA",
    "assembly": "ASSEMBLY",
}
FILE_FIELDS = tuple(FILE_ROLE_BY_FIELD)
LANE_TOKEN_BY_FIELD = {
    "short_reads_1": "default",
    "short_reads_2": "default",
    "fasta": "default",
    "assembly": "assembly",
}
CANONICAL_SAMPLESHEET_FIELDS = (
    "biosample_accession",
    "project_id",
    "project_sample_key",
    "sample_scope_token",
    "scope_token",
    "runscope_token",
    # A submitted label is canonical-ish for validation purposes: on its own
    # it must fail closed instead of silently degrading to legacy identity.
    "submitted_label",
    "sample_label",
    "submitted_sample_label",
    "raw_label",
    "label",
)


class ParentIdentityError(RuntimeError):
    """Raised when parent identity inputs or deployment are unusable."""


def _load_json(path: str | Path) -> Any:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ParentIdentityError(f"cannot read JSON {path}: {exc}") from exc


def _write_json(path: str | Path, value: Any) -> None:
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(
        af.canonical_json(value).decode("utf-8") + "\n", encoding="utf-8"
    )


_SUBMITTED_AT_PATTERN = re.compile(
    r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\+00:00$"
)


def _utc_now_canonical() -> str:
    """Capture one UTC submission event timestamp at second precision."""
    return (
        datetime.datetime.now(datetime.timezone.utc)
        .replace(microsecond=0)
        .isoformat()
    )


def _require_submitted_at(value: object, name: str) -> str:
    if not isinstance(value, str) or not _SUBMITTED_AT_PATTERN.fullmatch(value):
        raise ParentIdentityError(f"{name} must be a canonical UTC timestamp")
    try:
        datetime.datetime.strptime(value, "%Y-%m-%dT%H:%M:%S+00:00")
    except ValueError as exc:
        raise ParentIdentityError(f"{name} is not a valid UTC timestamp") from exc
    return value


def _creation_metadata_with_submitted_at(
    creation_metadata: object, submitted_at: str
) -> str:
    """Return canonical creation_metadata JSON carrying one stable timestamp."""
    if isinstance(creation_metadata, str):
        try:
            metadata = json.loads(creation_metadata)
        except (TypeError, ValueError, json.JSONDecodeError) as exc:
            raise ParentIdentityError(f"invalid creation_metadata JSON: {exc}") from exc
    else:
        raise ParentIdentityError("creation_metadata must be a JSON string")
    if not isinstance(metadata, dict):
        raise ParentIdentityError("creation_metadata must contain a JSON object")
    submitted_at = _require_submitted_at(submitted_at, "submitted_at")
    existing = metadata.get("submitted_at")
    if existing is not None and existing != submitted_at:
        raise ParentIdentityError("submitted_at conflicts with persisted value")
    metadata["submitted_at"] = submitted_at
    return af.canonical_json(metadata).decode("utf-8")


def _submitted_at_from_creation_metadata(
    creation_metadata: object, name: str
) -> str:
    if isinstance(creation_metadata, str):
        try:
            metadata = json.loads(creation_metadata)
        except (TypeError, ValueError, json.JSONDecodeError) as exc:
            raise ParentIdentityError(f"invalid {name}: {exc}") from exc
    elif isinstance(creation_metadata, Mapping):
        metadata = dict(creation_metadata)
    else:
        raise ParentIdentityError(f"{name} must contain creation_metadata")
    if not isinstance(metadata, dict) or "submitted_at" not in metadata:
        raise ParentIdentityError(f"{name} has no submitted_at")
    return _require_submitted_at(metadata["submitted_at"], f"{name}.submitted_at")


def _persisted_submitted_at(resume: Mapping[str, Any], envelope_dir: str | Path) -> str:
    """Read submitted_at once from the persisted summary and matching envelopes."""
    submitted_at = _submitted_at_from_creation_metadata(
        resume.get("creation_metadata"), "resumed summary"
    )
    nested = resume.get("submission")
    if isinstance(nested, Mapping):
        nested_value = _submitted_at_from_creation_metadata(
            nested.get("creation_metadata"), "resumed summary submission"
        )
        if nested_value != submitted_at:
            raise ParentIdentityError("resumed summary submitted_at values disagree")
    for path in sorted(Path(envelope_dir).glob("*.json")):
        envelope = _load_json(path)
        if not isinstance(envelope, Mapping):
            continue
        if envelope.get("submission_id") not in (None, resume.get("submission_id")):
            continue
        submission = envelope.get("submission")
        if not isinstance(submission, Mapping):
            raise ParentIdentityError(f"envelope {path} has no submission object")
        envelope_value = _submitted_at_from_creation_metadata(
            submission.get("creation_metadata"), f"envelope {path}"
        )
        if envelope_value != submitted_at:
            raise ParentIdentityError(
                f"envelope {path} submitted_at does not match resumed summary"
            )
    return submitted_at


def _assert_envelope_submitted_at(path: str | Path, submitted_at: str) -> None:
    envelope = _load_json(path)
    if not isinstance(envelope, Mapping):
        raise ParentIdentityError(f"envelope {path} is not a mapping")
    submission = envelope.get("submission")
    if not isinstance(submission, Mapping):
        raise ParentIdentityError(f"envelope {path} has no submission object")
    actual = _submitted_at_from_creation_metadata(
        submission.get("creation_metadata"), f"envelope {path}"
    )
    if actual != submitted_at:
        raise ParentIdentityError(f"envelope {path} submitted_at was not mirrored")


def _preflight() -> dict[str, Any]:
    try:
        return af.require_identity_runtime(check_cli=True)
    except Exception as exc:
        raise ParentIdentityError(f"identity runtime preflight failed: {exc}") from exc


def _read_samplesheet(path: str | Path) -> list[dict[str, str]]:
    try:
        with Path(path).open("r", encoding="utf-8-sig", newline="") as handle:
            rows = [
                {key: value for key, value in row.items() if key is not None}
                for row in csv.DictReader(handle)
            ]
    except (OSError, csv.Error, UnicodeDecodeError) as exc:
        raise ParentIdentityError(f"cannot read samplesheet {path}: {exc}") from exc
    if not rows:
        raise ParentIdentityError(f"samplesheet {path} has no data rows")
    for index, row in enumerate(rows):
        sample_id = (row.get("sample_id") or "").strip()
        if not sample_id:
            raise ParentIdentityError(f"samplesheet row {index} has no sample_id")
        row["sample_id"] = sample_id
    seen: set[str] = set()
    for row in rows:
        sample_id = row["sample_id"]
        if sample_id in seen:
            raise ParentIdentityError(f"duplicate samplesheet sample_id: {sample_id!r}")
        seen.add(sample_id)
    return rows


def _biosample_policy(config: Mapping[str, Any] | None) -> Any:
    if config is None:
        return None
    value = config.get("biosample_policy")
    if not isinstance(value, Mapping):
        return None
    try:
        return af.biosample_policy_from_mapping(value)
    except Exception as exc:
        raise ParentIdentityError(f"invalid biosample validation policy: {exc}") from exc


def _resolution_rows(rows: Sequence[Mapping[str, str]]) -> list[dict[str, str]]:
    """Adapt samplesheet columns to the canonical resolver without inventing IDs."""
    prepared: list[dict[str, str]] = []
    for row in rows:
        data = {
            key: value
            for key, value in row.items()
            if value is not None and str(value).strip() != ""
        }
        has_canonical = any(field in data for field in CANONICAL_SAMPLESHEET_FIELDS)
        if has_canonical:
            if "legacy_sample_id" in data or "legacy_label" in data:
                raise ParentIdentityError(
                    f"sample {row['sample_id']!r} mixes canonical identity fields "
                    "with a legacy_sample_id"
                )
        else:
            data["legacy_sample_id"] = row["sample_id"]
        prepared.append(data)
    return prepared


def _resolve_samplesheet(
    rows: Sequence[Mapping[str, str]], policy: Any
) -> tuple[Any, ...]:
    try:
        return af.resolve_submission_samples(_resolution_rows(rows), policy)
    except Exception as exc:
        raise ParentIdentityError(f"sample identity resolution failed: {exc}") from exc


def _request_entries(inputs: Any) -> list[Mapping[str, Any]]:
    entries: Sequence[Any]
    if isinstance(inputs, Mapping):
        entries = [inputs]
    elif isinstance(inputs, Sequence) and not isinstance(inputs, (str, bytes)):
        entries = inputs
    else:
        raise ParentIdentityError("adapter request inputs must be a mapping or a list")
    result: list[Mapping[str, Any]] = []
    for index, entry in enumerate(entries):
        if not isinstance(entry, Mapping):
            raise ParentIdentityError(f"adapter request inputs[{index}] is not a mapping")
        result.append(entry)
    if not result:
        raise ParentIdentityError("adapter request inputs must not be empty")
    return result


def _envelope_name(adapter: str, run_id: str) -> str:
    safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", f"{adapter}_{run_id}").strip("_")
    suffix = af.H(["identity_envelope_name", adapter, run_id])[:12]
    return f"envelope_{safe[:100]}_{suffix}.json"


def _digest_request(args: argparse.Namespace) -> dict[str, Any]:
    preflight = _preflight()
    config = _load_json(args.config) if args.config else {}
    policy = _biosample_policy(config)
    samplesheet = _read_samplesheet(args.samplesheet)
    resolved = _resolve_samplesheet(samplesheet, policy)
    resolved_by_source = {row["sample_id"]: item for row, item in zip(samplesheet, resolved)}

    request = _load_json(args.request)
    adapter = str(request.get("adapter") or args.adapter or "")
    pipeline = str(request.get("pipeline") or "")
    pipeline_version = str(request.get("pipeline_version") or "")
    if not adapter or not pipeline or not pipeline_version:
        raise ParentIdentityError(
            "adapter request must declare adapter, pipeline, and pipeline_version"
        )
    if request.get("parameters") is None:
        raise ParentIdentityError("adapter request must declare parameters")
    params_digest = af.params_digest(request["parameters"])
    run_id = str(request.get("run_id") or "")
    if not run_id:
        raise ParentIdentityError("adapter request must declare run_id")

    work_dir = Path(args.work_dir).resolve() if args.work_dir else Path.cwd()
    entries = _request_entries(request.get("inputs"))
    grouped: dict[str, dict[str, Any]] = {}
    for entry_index, entry in enumerate(entries, start=1):
        request_sample_id = str(entry.get("sample_id") or "").strip()
        if not request_sample_id:
            raise ParentIdentityError("every adapter input entry must declare sample_id")
        # FUNCSCAN cohorts may carry bin/genome IDs as sample_id and the
        # biological samplesheet ID as source_sample_id. Identity is resolved
        # from the biological source, never inferred from a filename.
        source_id = str(entry.get("source_sample_id") or request_sample_id).strip()
        sample = resolved_by_source.get(source_id)
        if sample is None:
            raise ParentIdentityError(
                f"adapter request sample {request_sample_id!r} (source "
                f"{source_id!r}) is absent from the samplesheet"
            )
        sample_key = sample.sample_key
        group = grouped.setdefault(
            sample_key,
            {
                "sample": sample,
                "source_sample_id": source_id,
                "request_sample_ids": [],
                "logical_rows": [],
                "input_files": [],
            },
        )
        group["request_sample_ids"].append(request_sample_id)

        entry_has_input = False
        for field in FILE_FIELDS:
            value = entry.get(field)
            if value is None or str(value).strip() == "":
                continue
            candidate = Path(str(value))
            if not candidate.is_absolute():
                candidate = work_dir / candidate
            if not candidate.is_file():
                raise ParentIdentityError(
                    f"identity input {field!r} for sample {request_sample_id!r} is not a "
                    f"readable file: {candidate}"
                )
            raw = candidate.read_bytes()
            role = FILE_ROLE_BY_FIELD[field]
            # R1/R2 from one entry share a lane token (distinct roles). Every
            # additional entry gets an explicit distinct token, including two
            # genome/bin FASTA files from the same biological sample.
            if len(entries) == 1:
                slot_token = LANE_TOKEN_BY_FIELD[field]
            elif field in ("short_reads_1", "short_reads_2"):
                slot_token = f"lane-{entry_index}"
            elif field == "assembly":
                slot_token = f"assembly-{entry_index}"
            else:
                slot_token = f"genome-{entry_index}"
            row = {
                "role": role,
                "content_digest": af.H_bytes(raw),
                "media_type": af.infer_media_type(raw),
                "slot_token": slot_token,
                "source_field": field,
                "request_sample_id": request_sample_id,
                "source_sample_id": source_id,
                "entry_index": entry_index,
            }
            group["logical_rows"].append(row)
            group["input_files"].append(
                af.InputFile(
                    sample_id=sample_key,
                    role=row["role"],
                    content_digest=row["content_digest"],
                    media_type=row["media_type"],
                    slot_token=row["slot_token"],
                )
            )
            entry_has_input = True
        if not entry_has_input:
            raise ParentIdentityError(
                f"adapter request sample {request_sample_id!r} declares no identity-hashable input"
            )

    records: list[dict[str, Any]] = []
    for sample_key in sorted(grouped):
        group = grouped[sample_key]
        input_files = group["input_files"]
        request_digest = af.sample_request_digest(
            adapter=adapter,
            pipeline=pipeline,
            pipeline_version=pipeline_version,
            sample_id_value=sample_key,
            inputs=input_files,
            params=request["parameters"],
        )
        record = group["sample"].to_dict()
        record.update(
            {
                "sample_key": sample_key,
                "sample_id": sample_key,
                "source_sample_id": group["source_sample_id"],
                "request_sample_ids": group["request_sample_ids"],
                "sample_role": adapter,
                "params_digest": params_digest,
                "request_digest": request_digest,
                "sample_input_manifest": af.sample_input_manifest(input_files),
                "inputs": group["logical_rows"],
                "request_adapter": adapter,
                "request_pipeline": pipeline,
                "request_pipeline_version": pipeline_version,
                "request_run_id": run_id,
                "envelope_name": _envelope_name(adapter, run_id),
            }
        )
        records.append(record)

    payload = {
        "command": "digest-request",
        "package_version": af.VERSION,
        "runtime": {
            "python_version": preflight["runtime_python_version"],
            "cli_path": preflight.get("cli_path"),
        },
        "adapter": adapter,
        "pipeline": pipeline,
        "pipeline_version": pipeline_version,
        "run_id": run_id,
        "params_digest": params_digest,
        "records": records,
    }
    _write_json(args.output, payload)
    return payload


def _finalize_submission(args: argparse.Namespace) -> dict[str, Any]:
    preflight = _preflight()
    config = _load_json(args.config) if args.config else {}
    policy = _biosample_policy(config)
    samplesheet = _read_samplesheet(args.samplesheet)
    resolved = _resolve_samplesheet(samplesheet, policy)

    digest_payloads = [_load_json(path) for path in args.digests]
    if not digest_payloads:
        raise ParentIdentityError("finalize-submission requires at least one digest JSON")
    records: list[dict[str, Any]] = []
    for payload in digest_payloads:
        if payload.get("command") != "digest-request":
            raise ParentIdentityError("digest artifact has an unexpected command")
        if payload.get("package_version") != af.VERSION:
            raise ParentIdentityError("digest artifact was produced by a different identity version")
        batch = payload.get("records")
        if not isinstance(batch, list) or not batch:
            raise ParentIdentityError("digest artifact has no sample records")
        records.extend(batch)

    request_ids = [
        (str(payload.get("adapter")), str(payload.get("run_id")))
        for payload in digest_payloads
    ]
    duplicates = sorted({item for item in request_ids if request_ids.count(item) > 1})
    if duplicates:
        raise ParentIdentityError(
            "duplicate adapter/run_id identity requests are not allowed: "
            f"{duplicates!r}"
        )

    if args.resume_envelope and not Path(args.resume_envelope).is_file():
        raise ParentIdentityError(
            f"resume envelope does not exist: {args.resume_envelope}"
        )

    try:
        global_fingerprint = af.submission_request_fingerprint(records)
        if args.resume_envelope:
            resume = _load_json(args.resume_envelope)
            submission_id = af.validate_resume_envelope(resume, records)
            submitted_at = _persisted_submitted_at(resume, args.envelope_dir)
            reused = True
        else:
            submission_id = af.new_submission_id()
            submitted_at = _utc_now_canonical()
            reused = False
        submission = af.build_submission_envelope(submission_id, records)
        submission["creation_metadata"] = _creation_metadata_with_submitted_at(
            submission["creation_metadata"], submitted_at
        )
    except ParentIdentityError:
        raise
    except Exception as exc:
        raise ParentIdentityError(f"submission identity failed: {exc}") from exc

    try:
        submission_sample_rows = af.build_submission_sample_rows(submission_id, records)
    except af.IdentityError as exc:
        raise ParentIdentityError(
            f"submission_sample uniqueness violation: {exc}"
        ) from exc

    artifacts: dict[str, list[dict[str, str]]] = {
        af.CANONICAL_SAMPLE_IDENTITY_SCHEMA.filename: af.build_canonical_sample_identity_rows(
            resolved, submission_id
        ),
        af.SAMPLE_ALIAS_SCHEMA.filename: af.build_sample_aliases(resolved, submission_id),
        af.SAMPLE_RUN_ACCESSION_SCHEMA.filename: af.build_sample_run_accessions(
            resolved, submission_id
        ),
        af.SUBMISSION_SCHEMA.filename: [
            {
                "submission_id": submission["submission_id"],
                "creation_metadata": submission["creation_metadata"],
                "submission_schema_version": submission["submission_schema_version"],
                "identity_implementation_version": submission[
                    "identity_implementation_version"
                ],
            }
        ],
        af.SUBMISSION_SAMPLE_SCHEMA.filename: submission_sample_rows,
    }
    try:
        written = af.write_canonical_artifacts(args.output_dir, artifacts)
    except Exception as exc:
        raise ParentIdentityError(f"canonical identity artifact writing failed: {exc}") from exc
    artifact_digests = {
        path.name: af.H_bytes(path.read_bytes()) for path in sorted(written)
    }

    runtime_provenance: dict[str, Any] = {"preflight": preflight}
    if args.runtime_provenance:
        if not Path(args.runtime_provenance).is_file():
            raise ParentIdentityError(
                f"runtime provenance does not exist: {args.runtime_provenance}"
            )
        loaded = _load_json(args.runtime_provenance)
        if not isinstance(loaded, Mapping):
            raise ParentIdentityError("runtime provenance must be a JSON mapping")
        runtime_provenance["provenance"] = dict(loaded)

    envelope_outputs: list[dict[str, str]] = []
    for payload in digest_payloads:
        batch = payload["records"]
        batch_fingerprint = af.submission_request_fingerprint(batch)
        envelope: dict[str, Any] = {
            "identity_envelope_version": IDENTITY_ENVELOPE_VERSION,
            "package_version": af.VERSION,
            "implementation_version": af.IDENTITY_IMPL_VERSION,
            "af_label_version": af.AF_LABEL_VERSION,
            "submission_id": submission_id,
            "submission_request_fingerprint": global_fingerprint,
            "batch_request_fingerprint": batch_fingerprint,
            "adapter": payload["adapter"],
            "pipeline": payload["pipeline"],
            "pipeline_version": payload["pipeline_version"],
            "run_id": payload["run_id"],
            "params_digest": payload["params_digest"],
            "samples": batch,
            "submission": submission,
            "canonical_artifact_digests": artifact_digests,
            "runtime_provenance": runtime_provenance,
        }
        name = str(batch[0]["envelope_name"])
        envelope_path = Path(args.envelope_dir) / name
        _write_json(envelope_path, envelope)
        _assert_envelope_submitted_at(envelope_path, submitted_at)
        envelope_outputs.append(
            {
                "name": name,
                "adapter": str(payload["adapter"]),
                "run_id": str(payload["run_id"]),
                "batch_request_fingerprint": batch_fingerprint,
            }
        )

    summary = {
        "command": "finalize-submission",
        "package_version": af.VERSION,
        "runtime": {
            "python_version": preflight["runtime_python_version"],
            "cli_path": preflight.get("cli_path"),
        },
        "submission_id": submission_id,
        "resumed": reused,
        "submission_request_fingerprint": global_fingerprint,
        "submission": submission,
        "canonical_artifact_digests": artifact_digests,
        "envelopes": envelope_outputs,
    }
    # The summary is also the persisted resume envelope: promote the canonical
    # submission fields to the top level so validate_resume_envelope() can read
    # it directly on the next run.
    summary.update(submission)
    _write_json(args.summary, summary)
    written_summary = _load_json(args.summary)
    if not isinstance(written_summary, Mapping):
        raise ParentIdentityError("written summary is not a mapping")
    summary_value = _submitted_at_from_creation_metadata(
        written_summary.get("creation_metadata"), "written summary"
    )
    nested_summary = written_summary.get("submission")
    if isinstance(nested_summary, Mapping):
        nested_value = _submitted_at_from_creation_metadata(
            nested_summary.get("creation_metadata"), "written summary submission"
        )
        if nested_value != summary_value:
            raise ParentIdentityError("written summary submitted_at values disagree")
    if summary_value != submitted_at:
        raise ParentIdentityError("written summary submitted_at was not mirrored")
    return summary


def _load_json_or_literal(value: str | None, name: str) -> Any:
    if value is None:
        return None
    text = value.strip()
    if not text:
        return None
    if text.startswith("{") or text.startswith("["):
        try:
            return json.loads(text)
        except json.JSONDecodeError as exc:
            raise ParentIdentityError(f"invalid JSON supplied for {name}: {exc}") from exc
    return _load_json(text)


def _phase3_metadata_view(metadata: object) -> object:
    """Return the adapter's namespaced Phase 3 evidence as a flat view.

    MAG keeps its native metadata untouched: Phase 3 lives under
    ``metadata.phase3`` and never replaces ``metadata.binning_status``. Only
    this parent-side finalize command flattens that namespace in memory.
    ``phase3_identity`` is accepted as a transitional alias.
    """
    if not isinstance(metadata, Mapping):
        return metadata
    for namespace in ("phase3", "phase3_identity"):
        nested = metadata.get(namespace)
        if isinstance(nested, Mapping):
            view = dict(nested)
            for key, value in metadata.items():
                if key != namespace:
                    view.setdefault(key, value)
            return view
    return metadata


def _phase3_preflight(args: argparse.Namespace) -> dict[str, Any]:
    # Submission eligibility is decided before any persistent identity-root
    # work. The installed resolver remains the only classifier; mixed modes
    # fail with its existing MixedSubmissionError behavior.
    config = _load_json(args.config) if args.config else {}
    samplesheet = _read_samplesheet(args.samplesheet)
    resolved = _resolve_samplesheet(samplesheet, _biosample_policy(config))
    modes = {item.mode for item in resolved}
    if len(modes) != 1:
        raise ParentIdentityError(
            f"submission must be consistently canonical or legacy-only; found modes: {sorted(modes)}"
        )
    submission_mode = modes.pop()

    try:
        root = p3.require_isolated_identity_root(
            args.root,
            args.work_dir,
            args.outdir,
            base_dir=args.base_dir,
        )
    except p3.Phase3IdentityError as exc:
        raise ParentIdentityError(str(exc)) from exc
    payload = {
        "command": "phase3-preflight",
        "contract_version": p3.PHASE3_CONTRACT_VERSION,
        "identity_impl_version": af.IDENTITY_IMPL_VERSION,
        "identity_root": str(root),
        "attempt_root": str(root / "v1" / "attempts"),
        "object_root": str(root / "v1" / "objects" / af.AF_FASTA_VERSION),
        "submission_mode": submission_mode,
        "sample_count": len(resolved),
        "status": "ok",
    }
    _write_json(args.output, payload)
    return payload


def _finalize_phase3(args: argparse.Namespace) -> dict[str, Any]:
    try:
        payload = p3.finalize_phase3(
            root=args.root,
            envelope=_load_json(args.envelope),
            summary=_load_json(args.summary_input),
            metadata=_phase3_metadata_view(_load_json(args.metadata)),
            output_dir=args.output_dir,
            additional_args_stages=_load_json_or_literal(
                args.additional_args_stages, "additional_args_stages"
            ),
        )
    except p3.Phase3IdentityError as exc:
        raise ParentIdentityError(str(exc)) from exc
    _write_json(args.output, payload)
    return payload


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    digest = subparsers.add_parser("digest-request")
    digest.add_argument("--samplesheet", required=True)
    digest.add_argument("--request", required=True)
    digest.add_argument("--config")
    digest.add_argument("--work-dir")
    digest.add_argument("--adapter", default="")
    digest.add_argument("--output", required=True)
    digest.set_defaults(handler=_digest_request)

    finalize = subparsers.add_parser("finalize-submission")
    finalize.add_argument("--samplesheet", required=True)
    finalize.add_argument("--digests", nargs="+", required=True)
    finalize.add_argument("--config")
    finalize.add_argument("--resume-envelope")
    finalize.add_argument("--runtime-provenance")
    finalize.add_argument("--output-dir", required=True)
    finalize.add_argument("--envelope-dir", required=True)
    finalize.add_argument("--summary", required=True)
    finalize.set_defaults(handler=_finalize_submission)

    phase3_preflight = subparsers.add_parser("phase3-preflight")
    phase3_preflight.add_argument("--root", required=True)
    phase3_preflight.add_argument("--work-dir", required=True)
    phase3_preflight.add_argument("--outdir", required=True)
    phase3_preflight.add_argument("--base-dir", required=True)
    phase3_preflight.add_argument("--output", required=True)
    phase3_preflight.add_argument("--samplesheet", required=True)
    phase3_preflight.add_argument("--config")
    phase3_preflight.set_defaults(handler=_phase3_preflight)

    phase3_finalize = subparsers.add_parser("finalize-phase3")
    phase3_finalize.add_argument("--root", required=True)
    phase3_finalize.add_argument("--envelope", required=True)
    phase3_finalize.add_argument("--summary-input", required=True)
    phase3_finalize.add_argument("--metadata", required=True)
    phase3_finalize.add_argument("--output-dir", required=True)
    phase3_finalize.add_argument("--additional-args-stages")
    phase3_finalize.add_argument("--output", required=True)
    phase3_finalize.set_defaults(handler=_finalize_phase3)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        payload = args.handler(args)
    except ParentIdentityError as exc:
        sys.stderr.write(f"archeaflow-identity-parent: {exc}\n")
        return 2
    sys.stdout.write(af.canonical_json(payload).decode("utf-8") + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
