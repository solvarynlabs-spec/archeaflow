#!/usr/bin/env python3
"""Parent-owned Stage 2 immutable Phase 4 genome registry publisher.

This module is intentionally parent-side only. It composes the unchanged shared
identity package and the accepted Stage 1 Phase 4 helpers; it does not wire the
workflow, invoke a finalizer, change an adapter, or modify the shared package.
"""
from __future__ import annotations

import csv
import datetime
import fcntl
import io
import json
import os
import re
import shutil
import sys
import uuid
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

import archeaflow_identity as af

_HELPER_DIR = str(Path(__file__).resolve().parent)
if _HELPER_DIR not in sys.path:
    sys.path.insert(0, _HELPER_DIR)

import phase3_identity as p3  # noqa: E402
import phase4_identity as p4  # noqa: E402

PUBLICATION_CONTRACT_VERSION = "phase4_publication_v1"
CURRENT_POINTER_VERSION = 1
GENERATION_TAG = "phase4_generation_v1"

TABLE_FILES = tuple(sorted(p4.SCHEMAS))
POINTER_FIELDS = frozenset(
    {"pointer_version", "contract_version", "generation_id", "manifest_sha256"}
)

_TIMESTAMP_RE = re.compile(
    r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\+00:00$"
)


class Phase4PublisherError(RuntimeError):
    """Raised when an immutable Phase 4 publication cannot be completed."""


class Phase4IntegrityError(Phase4PublisherError):
    """Raised after commit when a published generation fails verification."""


def _require_mapping(value: object, name: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise Phase4PublisherError(f"{name} must be a mapping")
    return value


def _require_text(value: object, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise Phase4PublisherError(f"{name} must be a non-empty string")
    for char in ("\t", "\r", "\n"):
        if char in value:
            raise Phase4PublisherError(f"{name} must not contain tabs or newlines")
    return value


def require_canonical_timestamp(value: object, name: str) -> str:
    """Require an exact UTC second-precision event timestamp."""
    text = _require_text(value, name)
    if not _TIMESTAMP_RE.fullmatch(text):
        raise Phase4PublisherError(
            f"{name} must be YYYY-MM-DDTHH:MM:SS+00:00, got {text!r}"
        )
    try:
        datetime.datetime.strptime(text, "%Y-%m-%dT%H:%M:%S+00:00")
    except ValueError as exc:
        raise Phase4PublisherError(f"{name} is not a valid UTC timestamp") from exc
    return text


def _canonical_bytes(value: Mapping[str, Any]) -> bytes:
    return af.canonical_json(dict(value))


def _require_canonical_json_bytes(data: bytes, value: object, name: str) -> Mapping[str, Any]:
    if not isinstance(data, bytes):
        raise Phase4PublisherError(f"{name} must be bytes")
    try:
        parsed = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise Phase4PublisherError(f"{name} is not valid JSON: {exc}") from exc
    if not isinstance(parsed, dict):
        raise Phase4PublisherError(f"{name} must contain a JSON object")
    if _canonical_bytes(parsed) + b"\n" != data:
        raise Phase4PublisherError(f"{name} is not canonical AF-CJSON-1 with one LF")
    if parsed != value:
        raise Phase4PublisherError(f"{name} does not match the expected value")
    return parsed


def _read_tsv(path: Path, schema: af.TSVSchema) -> list[dict[str, str]]:
    try:
        return p3.read_tsv_rows(path, schema)
    except p3.Phase3IdentityError as exc:
        raise Phase4PublisherError(str(exc)) from exc


def _require_file(path: Path, name: str) -> Path:
    if not path.is_file():
        raise Phase4PublisherError(f"missing {name}: {path}")
    return path


def _submitted_at_from_creation_metadata(creation_metadata: object, name: str) -> str:
    if isinstance(creation_metadata, str):
        try:
            metadata = json.loads(creation_metadata)
        except (TypeError, ValueError, json.JSONDecodeError) as exc:
            raise Phase4PublisherError(f"invalid {name}: {exc}") from exc
    elif isinstance(creation_metadata, Mapping):
        metadata = dict(creation_metadata)
    else:
        raise Phase4PublisherError(f"{name} has no creation_metadata")
    if not isinstance(metadata, dict) or "submitted_at" not in metadata:
        raise Phase4PublisherError(f"{name} has no submitted_at")
    return require_canonical_timestamp(metadata["submitted_at"], f"{name}.submitted_at")


def _attempt_timestamp(attempt: Mapping[str, str]) -> str:
    value = attempt.get("completed_at") or attempt.get("created_at")
    return require_canonical_timestamp(value, "binning attempt event timestamp")


def load_evidence(
    *,
    root: object,
    phase2_dir: object,
    phase3_dir: object,
    base_dir: object | None = None,
    validate_root: bool = True,
) -> dict[str, Any]:
    """Load read-only Phase 2/Phase 3 evidence from canonical artifacts.

    ``validate_root`` performs the Phase 3 lock probe. Callers that already
    completed root preflight before taking the Phase 4 publication lock pass
    ``False`` so the transaction holds exactly one exclusive flock.
    """
    base = (
        p3.require_identity_root(root, base_dir)
        if validate_root
        else p3.canonicalize_path(root, "identity_root", base_dir)
    )
    phase2 = Path(phase2_dir).expanduser().resolve()
    phase3 = Path(phase3_dir).expanduser().resolve()

    submission_rows = {
        row["submission_id"]: row
        for row in _read_tsv(
            _require_file(phase2 / "submission.tsv", "submission.tsv"),
            af.SUBMISSION_SCHEMA,
        )
    }
    submission_sample_rows: dict[tuple[str, str], dict[str, str]] = {}
    for row in _read_tsv(
        _require_file(phase2 / "submission_sample.tsv", "submission_sample.tsv"),
        af.SUBMISSION_SAMPLE_SCHEMA,
    ):
        key = (p4.require_submission(row["submission_id"]), p4.require_sha256(row["sample_id"], "sample_id"))
        if key in submission_sample_rows:
            raise Phase4PublisherError(f"duplicate submission sample {key!r}")
        submission_sample_rows[key] = row

    canonical_samples: set[str] = set()
    for row in _read_tsv(
        _require_file(
            phase2 / "canonical_sample_identity.tsv", "canonical_sample_identity.tsv"
        ),
        af.CANONICAL_SAMPLE_IDENTITY_SCHEMA,
    ):
        canonical_samples.add(p4.require_sha256(row["sample_id"], "sample_id"))

    assembly_attempts = {
        row["assembly_attempt_id"]: row
        for row in _read_tsv(
            _require_file(phase3 / "assembly_attempt.tsv", "assembly_attempt.tsv"),
            p3.ASSEMBLY_ATTEMPT_SCHEMA,
        )
    }
    binning_attempts = {
        row["binning_attempt_id"]: row
        for row in _read_tsv(
            _require_file(phase3 / "binning_attempt.tsv", "binning_attempt.tsv"),
            p3.BINNING_ATTEMPT_SCHEMA,
        )
    }
    binning_contexts = {
        row["binning_context_id"]: row
        for row in _read_tsv(
            _require_file(phase3 / "binning_context.tsv", "binning_context.tsv"),
            p3.BINNING_CONTEXT_SCHEMA,
        )
    }
    sequence_objects = p4.load_sequence_object_index(
        _require_file(phase3 / "sequence_object.tsv", "sequence_object.tsv")
    )

    for name, rows in (
        ("assembly_attempt", assembly_attempts),
        ("binning_attempt", binning_attempts),
    ):
        for key, row in rows.items():
            require_canonical_timestamp(row.get("created_at"), f"{name} {key} created_at")
            require_canonical_timestamp(row.get("completed_at"), f"{name} {key} completed_at")
    for key, row in sequence_objects.items():
        require_canonical_timestamp(row.get("created_at"), f"sequence_object {key} created_at")

    _verify_sequence_object_bytes(base, sequence_objects)

    return {
        "identity_root": base,
        "phase2_dir": phase2,
        "phase3_dir": phase3,
        "submission_rows": submission_rows,
        "submission_samples": set(submission_sample_rows),
        "submission_sample_rows": submission_sample_rows,
        "canonical_samples": canonical_samples,
        "assembly_attempts": assembly_attempts,
        "binning_attempts": binning_attempts,
        "binning_contexts": binning_contexts,
        "sequence_objects": sequence_objects,
    }


def _verify_sequence_object_bytes(
    root: Path, sequence_objects: Mapping[tuple[str, str], Mapping[str, str]]
) -> None:
    object_root = root / "v1" / "objects" / af.AF_FASTA_VERSION
    for (normalization, digest), row in sequence_objects.items():
        if normalization != af.AF_FASTA_VERSION:
            raise Phase4PublisherError(f"unsupported sequence object version {normalization!r}")
        path = object_root / f"{digest}.fasta"
        if not path.is_file():
            raise Phase4PublisherError(f"missing sequence object bytes: {path}")
        data = path.read_bytes()
        if af.H_bytes(data) != digest:
            raise Phase4PublisherError(f"sequence object digest mismatch: {path}")
        if row.get("byte_size") != str(len(data)):
            raise Phase4PublisherError(f"sequence object byte_size mismatch: {path}")


def submission_submitted_at(evidence: Mapping[str, Any], submission_id: object) -> str:
    """Return the persisted submitted_at for an eligible Phase 2 submission."""
    submission_id = p4.require_submission(submission_id)
    row = evidence["submission_rows"].get(submission_id)
    if row is None:
        raise Phase4PublisherError(f"unknown submission {submission_id!r}")
    return _submitted_at_from_creation_metadata(
        row.get("creation_metadata"), f"submission {submission_id}"
    )


def _empty_failure() -> dict[str, str]:
    return {
        "subject_kind": "",
        "submission_id": "",
        "sample_id": "",
        "slot_token": "",
        "binning_attempt_id": "",
        "mag_id": "",
        "native_bin_id": "",
        "binner": "",
        "failure_code": "",
        "failure_message": "",
        "expected_value": "",
        "observed_value": "",
        "created_at": "",
    }


def _make_failure_row(
    candidate: Mapping[str, Any],
    *,
    created_at: str,
    evidence: Mapping[str, Any],
    failure_code: str | None = None,
    failure_message: str | None = None,
    expected_value: str | None = None,
    observed_value: str | None = None,
) -> dict[str, str]:
    row = _empty_failure()
    for key in row:
        if key == "created_at":
            continue
        row[key] = str(candidate.get(key) or "")
    if expected_value is not None:
        row["expected_value"] = expected_value
    if observed_value is not None:
        row["observed_value"] = observed_value
    row["subject_kind"] = _require_text(row["subject_kind"], "subject_kind")
    if row["subject_kind"] not in p4.SUBJECT_KINDS:
        raise Phase4PublisherError(f"unsupported failure subject {row['subject_kind']!r}")
    row["failure_code"] = failure_code or _require_text(
        row["failure_code"], "failure_code"
    )
    if row["failure_code"] not in p4.FAILURE_CODES:
        raise Phase4PublisherError(f"unsupported failure code {row['failure_code']!r}")
    row["failure_message"] = failure_message or _require_text(
        row["failure_message"], "failure_message"
    )
    row["created_at"] = require_canonical_timestamp(created_at, "failure created_at")
    if row["subject_kind"] == "BINNING_ATTEMPT_OUTPUT":
        attempt_id = p4.require_sha256(row["binning_attempt_id"], "binning_attempt_id")
        attempt = evidence["binning_attempts"].get(attempt_id)
        if attempt is None:
            raise Phase4PublisherError(f"unknown binning attempt {attempt_id!r}")
        if not row["sample_id"]:
            row["sample_id"] = str(attempt.get("sample_id") or "")
        row["slot_token"] = ""
    else:
        if not row["sample_id"]:
            raise Phase4PublisherError("input failure requires sample_id")
        p4.require_sha256(row["sample_id"], "sample_id")
        if not row["slot_token"]:
            raise Phase4PublisherError("input failure requires slot_token")
        row["binning_attempt_id"] = ""
    validated = p4.validate_phase4_failure_rows(
        [row], binning_attempts=evidence["binning_attempts"]
    )
    return validated[0]


def _failure_key(row: Mapping[str, str]) -> tuple[str, ...]:
    return tuple(row[column] for column in p4.PHASE4_FAILURES_SCHEMA.unique_keys[0])


def _append_failure(
    failures: list[dict[str, str]],
    row: Mapping[str, str],
    evidence: Mapping[str, Any],
) -> None:
    prepared = p4.validate_phase4_failure_rows(
        [row], binning_attempts=evidence["binning_attempts"]
    )[0]
    key = _failure_key(prepared)
    for existing in failures:
        if _failure_key(existing) == key:
            if {k: v for k, v in existing.items() if k != "created_at"} != {
                k: v for k, v in prepared.items() if k != "created_at"
            }:
                raise Phase4PublisherError(f"immutable failure conflict {key!r}")
            return
    failures.append(prepared)


def _require_binner_evidence(
    value: object,
    *,
    attempt_id: str,
    context_id: str,
    binner: str,
    native_bin_id: str,
) -> str | None:
    """Return None when evidence matches; otherwise a failure code."""
    if not isinstance(value, Mapping):
        return "BINNER_EVIDENCE_MISSING"
    expected = {
        "binning_attempt_id": attempt_id,
        "binning_context_id": context_id,
        "binner": binner,
        "native_bin_id": native_bin_id,
    }
    for name, wanted in expected.items():
        if value.get(name) != wanted:
            return "BINNER_EVIDENCE_MISMATCH"
    return None


def _build_input_candidates(
    candidates: Sequence[Mapping[str, Any]],
    evidence: Mapping[str, Any],
    registry: list[dict[str, str]],
    inputs: list[dict[str, str]],
    failures: list[dict[str, str]],
) -> None:
    for item in candidates:
        candidate = _require_mapping(item, "input genome candidate")
        submission_id = p4.require_submission(candidate.get("submission_id"))
        submitted_at = submission_submitted_at(evidence, submission_id)
        sample_id = p4.require_sha256(candidate.get("sample_id"), "sample_id")
        role = _require_text(candidate.get("role"), "role").upper()
        slot_token = candidate.get("slot_token")
        if not slot_token:
            slot_token = p4.expected_slot_token(
                role,
                int(candidate.get("entry_index", 1)),
                int(candidate.get("entry_count", 1)),
            )
        failure_base = dict(candidate)
        failure_base.update(
            {
                "subject_kind": "INPUT_GENOME_SOURCE",
                "submission_id": submission_id,
                "sample_id": sample_id,
                "slot_token": str(slot_token),
            }
        )
        if role not in p4.ELIGIBLE_INPUT_ROLES:
            _append_failure(
                failures,
                _make_failure_row(
                    failure_base,
                    created_at=submitted_at,
                    evidence=evidence,
                    failure_code="INELIGIBLE_ROLE",
                    failure_message=f"role {role!r} is not an eligible input genome",
                ),
                evidence,
            )
            continue

        fasta_bytes = candidate.get("fasta_bytes")
        if type(fasta_bytes) is not bytes:
            _append_failure(
                failures,
                _make_failure_row(
                    failure_base,
                    created_at=submitted_at,
                    evidence=evidence,
                    failure_code="INVALID_FASTA",
                    failure_message="input genome FASTA bytes are required",
                ),
                evidence,
            )
            continue
        raw_digest = p4.require_sha256(af.H_bytes(fasta_bytes), "envelope_content_digest")
        expected_raw = candidate.get("envelope_content_digest", raw_digest)
        if expected_raw != raw_digest:
            _append_failure(
                failures,
                _make_failure_row(
                    failure_base,
                    created_at=submitted_at,
                    evidence=evidence,
                    failure_code="CONTENT_DIGEST_CONFLICT",
                    failure_message="envelope content digest does not match FASTA bytes",
                    observed_value=raw_digest,
                    expected_value=str(expected_raw),
                ),
                evidence,
            )
            continue
        try:
            content_digest, genome_id = p4.derive_input_genome_identity(
                fasta_bytes, sample_id
            )
        except p4.Phase4IdentityError as exc:
            _append_failure(
                failures,
                _make_failure_row(
                    failure_base,
                    created_at=submitted_at,
                    evidence=evidence,
                    failure_code="INVALID_FASTA",
                    failure_message=str(exc),
                ),
                evidence,
            )
            continue
        if candidate.get("genome_id") and candidate["genome_id"] != genome_id:
            _append_failure(
                failures,
                _make_failure_row(
                    failure_base,
                    created_at=submitted_at,
                    evidence=evidence,
                    failure_code="GENOME_ID_MISMATCH",
                    failure_message="candidate input genome_id does not match derived identity",
                    observed_value=genome_id,
                    expected_value=str(candidate["genome_id"]),
                ),
                evidence,
            )
            continue
        pair = (submission_id, sample_id)
        submission_sample = evidence["submission_sample_rows"].get(pair)
        if submission_sample is None:
            raise Phase4PublisherError(f"submission/sample pair {pair!r} is not declared")
        registry_row = p4.build_genome_registry_row(
            genome_kind=p4.GENOME_KIND_INPUT,
            content_digest=content_digest,
            sample_id=sample_id,
            created_at=submitted_at,
            canonical_samples=evidence["canonical_samples"],
            sequence_objects=evidence["sequence_objects"],
        )
        other_registry = [row for row in registry if row["genome_id"] != genome_id]
        source_row = p4.build_input_genome_source_row(
            submission_id=submission_id,
            sample_id=sample_id,
            role=role,
            genome_id=genome_id,
            envelope_content_digest=raw_digest,
            media_type=_require_text(candidate.get("media_type"), "media_type"),
            request_digest=p4.require_sha256(
                candidate.get("request_digest", submission_sample["request_digest"]),
                "request_digest",
            ),
            params_digest=p4.require_sha256(
                candidate.get("params_digest", submission_sample["params_digest"]),
                "params_digest",
            ),
            created_at=submitted_at,
            submission_samples=evidence["submission_samples"],
            genome_registry_rows=[registry_row, *other_registry],
            slot_token=str(slot_token),
        )
        registry.append(registry_row)
        inputs.append(source_row)


def _build_mag_candidates(
    candidates: Sequence[Mapping[str, Any]],
    evidence: Mapping[str, Any],
    registry: list[dict[str, str]],
    outputs: list[dict[str, str]],
    failures: list[dict[str, str]],
) -> None:
    grouped: dict[str, list[Mapping[str, Any]]] = {}
    for item in candidates:
        candidate = _require_mapping(item, "MAG output candidate")
        attempt_id = p4.require_sha256(candidate.get("binning_attempt_id"), "binning_attempt_id")
        grouped.setdefault(attempt_id, []).append(candidate)

    for attempt_id, group in grouped.items():
        attempt = evidence["binning_attempts"].get(attempt_id)
        if attempt is None:
            raise Phase4PublisherError(f"unknown binning attempt {attempt_id!r}")
        timestamp = _attempt_timestamp(attempt)
        context_id = p4.require_sha256(
            attempt.get("binning_context_id"), "attempt binning_context_id"
        )
        context = evidence["binning_contexts"].get(context_id)
        if context is None:
            raise Phase4PublisherError(f"unknown binning context {context_id!r}")
        status = _require_text(attempt.get("binning_status"), "binning_status")
        if status not in p4.BINNING_STATUSES:
            raise Phase4PublisherError(f"unsupported binning status {status!r}")

        valid_pairs: list[tuple[dict[str, str], dict[str, str]]] = []
        failed = False
        for item in group:
            candidate = dict(item)
            submission_id = p4.require_submission(candidate.get("submission_id"))
            mag_id = _require_text(candidate.get("mag_id"), "mag_id")
            native_bin_id = _require_text(candidate.get("native_bin_id"), "native_bin_id")
            binner = _require_text(candidate.get("binner"), "binner")
            base = dict(candidate)
            base.update(
                {
                    "subject_kind": "BINNING_ATTEMPT_OUTPUT",
                    "submission_id": submission_id,
                    "binning_attempt_id": attempt_id,
                    "mag_id": mag_id,
                    "native_bin_id": native_bin_id,
                    "binner": binner,
                }
            )

            def fail(code: str, message: str, **extra: str) -> None:
                nonlocal failed
                failed = True
                values = dict(base)
                values.update(extra)
                _append_failure(
                    failures,
                    _make_failure_row(
                        values,
                        created_at=timestamp,
                        evidence=evidence,
                        failure_code=code,
                        failure_message=message,
                    ),
                    evidence,
                )

            if submission_id != attempt.get("submission_id"):
                fail("PROVENANCE_CONFLICT", "submission does not match binning attempt")
                continue
            if candidate.get("binning_context_id") not in (None, "", context_id):
                fail("CONTEXT_MISMATCH", "candidate context does not match binning attempt")
                continue
            if binner not in p4.ALLOWED_BINNERS:
                fail("BINNER_EVIDENCE_MISMATCH", f"unsupported binner {binner!r}")
                continue
            evidence_code = _require_binner_evidence(
                candidate.get("binner_evidence"),
                attempt_id=attempt_id,
                context_id=context_id,
                binner=binner,
                native_bin_id=native_bin_id,
            )
            if evidence_code is not None:
                fail(evidence_code, "binner evidence is missing or inconsistent")
                continue
            fasta_bytes = candidate.get("fasta_bytes")
            if type(fasta_bytes) is not bytes:
                fail("INVALID_FASTA", "MAG FASTA bytes are required")
                continue
            try:
                content_digest, genome_id = p4.derive_mag_genome_identity(
                    fasta_bytes, context_id
                )
            except p4.Phase4IdentityError as exc:
                fail("INVALID_FASTA", str(exc))
                continue
            if candidate.get("genome_id") and candidate["genome_id"] != genome_id:
                fail(
                    "GENOME_ID_MISMATCH",
                    "candidate MAG genome_id does not match derived identity",
                    observed_value=genome_id,
                    expected_value=str(candidate["genome_id"]),
                )
                continue
            registry_row, output_row = p4.build_binning_attempt_output_rows(
                binning_attempt_id=attempt_id,
                submission_id=submission_id,
                mag_id=mag_id,
                native_bin_id=native_bin_id,
                binner=binner,
                fasta_bytes=fasta_bytes,
                created_at=timestamp,
                binning_attempts=evidence["binning_attempts"],
                binning_contexts=evidence["binning_contexts"],
                sequence_objects=evidence["sequence_objects"],
                canonical_samples=evidence["canonical_samples"],
                submission_samples=evidence["submission_samples"],
            )
            valid_pairs.append((registry_row, output_row))

        seen_mag: dict[str, dict[str, str]] = {}
        for registry_row, output_row in valid_pairs:
            mag = output_row["mag_id"]
            if mag in seen_mag:
                failed = True
                _append_failure(
                    failures,
                    _make_failure_row(
                        {
                            "subject_kind": "BINNING_ATTEMPT_OUTPUT",
                            "submission_id": attempt.get("submission_id"),
                            "binning_attempt_id": attempt_id,
                            "mag_id": mag,
                            "binner": output_row["binner"],
                            "native_bin_id": output_row["native_bin_id"],
                        },
                        created_at=timestamp,
                        evidence=evidence,
                        failure_code="DUPLICATE_MAG_ID",
                        failure_message=f"duplicate mag_id {mag!r} in attempt {attempt_id!r}",
                    ),
                    evidence,
                )
            else:
                seen_mag[mag] = output_row

        seen_native: dict[tuple[str, str], dict[str, str]] = {}
        for registry_row, output_row in valid_pairs:
            native = output_row["native_bin_id"]
            if not native:
                continue
            key = (output_row["binner"], native)
            if key in seen_native:
                failed = True
                _append_failure(
                    failures,
                    _make_failure_row(
                        {
                            "subject_kind": "BINNING_ATTEMPT_OUTPUT",
                            "submission_id": attempt.get("submission_id"),
                            "binning_attempt_id": attempt_id,
                            "mag_id": output_row["mag_id"],
                            "binner": output_row["binner"],
                            "native_bin_id": native,
                        },
                        created_at=timestamp,
                        evidence=evidence,
                        failure_code="DUPLICATE_NATIVE_BIN_ID",
                        failure_message=(
                            f"duplicate native bin {key!r} in attempt {attempt_id!r}"
                        ),
                    ),
                    evidence,
                )
            else:
                seen_native[key] = output_row

        expected_count = 0
        if status == "SUCCESS":
            raw_count = attempt.get("recovered_bin_count")
            if isinstance(raw_count, bool) or not isinstance(raw_count, (int, str)):
                raise Phase4PublisherError(f"invalid recovered_bin_count for {attempt_id!r}")
            expected_count = int(raw_count)
            if expected_count < 1:
                raise Phase4PublisherError(f"SUCCESS attempt {attempt_id!r} has zero expected bins")
        if len(valid_pairs) != expected_count:
            failed = True
            _append_failure(
                failures,
                _make_failure_row(
                    {
                        "subject_kind": "BINNING_ATTEMPT_OUTPUT",
                        "submission_id": attempt.get("submission_id"),
                        "binning_attempt_id": attempt_id,
                    },
                    created_at=timestamp,
                    evidence=evidence,
                    failure_code="COUNT_MISMATCH",
                    failure_message=(
                        f"attempt {attempt_id!r} observed {len(valid_pairs)} bins, "
                        f"expected {expected_count}"
                    ),
                    observed_value=str(len(valid_pairs)),
                    expected_value=str(expected_count),
                ),
                evidence,
            )

        if failed:
            continue
        for registry_row, output_row in valid_pairs:
            registry.append(registry_row)
            outputs.append(output_row)


def _build_explicit_failures(
    candidates: Sequence[Mapping[str, Any]],
    evidence: Mapping[str, Any],
    failures: list[dict[str, str]],
) -> None:
    for item in candidates:
        candidate = _require_mapping(item, "failure candidate")
        subject = _require_text(candidate.get("subject_kind"), "subject_kind")
        if subject == "INPUT_GENOME_SOURCE":
            created_at = submission_submitted_at(evidence, candidate.get("submission_id"))
        elif subject == "BINNING_ATTEMPT_OUTPUT":
            attempt_id = p4.require_sha256(
                candidate.get("binning_attempt_id"), "binning_attempt_id"
            )
            attempt = evidence["binning_attempts"].get(attempt_id)
            if attempt is None:
                raise Phase4PublisherError(f"unknown binning attempt {attempt_id!r}")
            created_at = _attempt_timestamp(attempt)
        else:
            raise Phase4PublisherError(f"unsupported failure subject {subject!r}")
        _append_failure(
            failures,
            _make_failure_row(candidate, created_at=created_at, evidence=evidence),
            evidence,
        )


def build_candidate_tables(
    candidates: Mapping[str, Any], evidence: Mapping[str, Any]
) -> dict[str, list[dict[str, str]]]:
    """Build validated candidate rows from caller-supplied observations."""
    source = _require_mapping(candidates, "candidates")
    tables = empty_tables()
    try:
        _build_input_candidates(
            source.get("input_genomes", ()),
            evidence,
            tables["genome_registry.tsv"],
            tables["input_genome_source.tsv"],
            tables["phase4_failures.tsv"],
        )
        _build_mag_candidates(
            source.get("mag_outputs", ()),
            evidence,
            tables["genome_registry.tsv"],
            tables["binning_attempt_output.tsv"],
            tables["phase4_failures.tsv"],
        )
        _build_explicit_failures(
            source.get("failures", ()), evidence, tables["phase4_failures.tsv"]
        )
    except p4.Phase4IdentityError as exc:
        raise Phase4PublisherError(str(exc)) from exc
    return tables


def empty_tables() -> dict[str, list[dict[str, str]]]:
    return {filename: [] for filename in TABLE_FILES}


def _registry_key(row: Mapping[str, str]) -> tuple[str, ...]:
    return (row["genome_id"],)


def _registry_scope_key(row: Mapping[str, str]) -> tuple[str, ...]:
    return (row["genome_kind"], row["identity_scope_id"], row["content_digest"])


def _input_key(row: Mapping[str, str]) -> tuple[str, ...]:
    return (row["submission_id"], row["sample_id"], row["slot_token"])


def _output_key(row: Mapping[str, str]) -> tuple[str, ...]:
    return (row["binning_attempt_id"], row["mag_id"])


def _merge_table(
    existing: Sequence[Mapping[str, str]],
    incoming: Sequence[Mapping[str, str]],
    *,
    key: Callable[[Mapping[str, str]], tuple[str, ...]],
    name: str,
    scope: Callable[[Mapping[str, str]], tuple[str, ...]] | None = None,
) -> list[dict[str, str]]:
    merged = [dict(row) for row in existing]
    by_key = {key(row): index for index, row in enumerate(merged)}
    by_scope: dict[tuple[str, ...], str] = {}
    if scope is not None:
        for row in merged:
            by_scope[scope(row)] = key(row)[0]
    for item in incoming:
        row = dict(item)
        row_key = key(row)
        if row_key in by_key:
            old = merged[by_key[row_key]]
            comparable = lambda value: {k: v for k, v in value.items() if k != "created_at"}
            if comparable(old) != comparable(row):
                raise Phase4PublisherError(f"immutable row conflict in {name} for {row_key!r}")
            continue
        if scope is not None:
            scope_key = scope(row)
            if scope_key in by_scope and by_scope[scope_key] != row_key[0]:
                raise Phase4PublisherError(
                    f"immutable scoped identity conflict in {name} for {scope_key!r}"
                )
            by_scope[scope_key] = row_key[0]
        by_key[row_key] = len(merged)
        merged.append(row)
    return merged


def _reconcile_counts(
    tables: dict[str, list[dict[str, str]]], evidence: Mapping[str, Any]
) -> None:
    failures = tables["phase4_failures.tsv"]
    outputs = tables["binning_attempt_output.tsv"]
    failed_attempts = {
        row["binning_attempt_id"]
        for row in failures
        if row["subject_kind"] == "BINNING_ATTEMPT_OUTPUT" and row["binning_attempt_id"]
    }
    for attempt_id, attempt in evidence["binning_attempts"].items():
        rows = [row for row in outputs if row["binning_attempt_id"] == attempt_id]
        if attempt_id in failed_attempts:
            if rows:
                raise Phase4PublisherError(
                    f"failed binning attempt {attempt_id!r} has accepted output"
                )
            continue
        status = _require_text(attempt.get("binning_status"), "binning_status")
        if status not in p4.BINNING_STATUSES:
            raise Phase4PublisherError(f"unsupported binning status {status!r}")
        expected = 0
        if status == "SUCCESS":
            raw_count = attempt.get("recovered_bin_count")
            if isinstance(raw_count, bool) or not isinstance(raw_count, (int, str)):
                raise Phase4PublisherError(f"invalid recovered_bin_count for {attempt_id!r}")
            expected = int(raw_count)
            if expected < 1:
                raise Phase4PublisherError(f"SUCCESS attempt {attempt_id!r} has zero expected bins")
        if len(rows) != expected:
            if rows:
                raise Phase4PublisherError(
                    f"count mismatch contradicts accepted output for {attempt_id!r}"
                )
            _append_failure(
                failures,
                _make_failure_row(
                    {
                        "subject_kind": "BINNING_ATTEMPT_OUTPUT",
                        "submission_id": attempt.get("submission_id"),
                        "binning_attempt_id": attempt_id,
                    },
                    created_at=_attempt_timestamp(attempt),
                    evidence=evidence,
                    failure_code="COUNT_MISMATCH",
                    failure_message=(
                        f"attempt {attempt_id!r} observed 0 bins, expected {expected}"
                    ),
                    observed_value="0",
                    expected_value=str(expected),
                ),
                evidence,
            )
            failed_attempts.add(attempt_id)


def merge_tables(
    current: Mapping[str, Sequence[Mapping[str, str]]],
    candidate: Mapping[str, Sequence[Mapping[str, str]]],
    evidence: Mapping[str, Any],
) -> dict[str, list[dict[str, str]]]:
    """Merge candidate rows into the current generation without rewriting history."""
    merged = {
        "genome_registry.tsv": _merge_table(
            current.get("genome_registry.tsv", ()),
            candidate.get("genome_registry.tsv", ()),
            key=_registry_key,
            scope=_registry_scope_key,
            name="genome_registry.tsv",
        ),
        "input_genome_source.tsv": _merge_table(
            current.get("input_genome_source.tsv", ()),
            candidate.get("input_genome_source.tsv", ()),
            key=_input_key,
            name="input_genome_source.tsv",
        ),
        "binning_attempt_output.tsv": _merge_table(
            current.get("binning_attempt_output.tsv", ()),
            candidate.get("binning_attempt_output.tsv", ()),
            key=_output_key,
            name="binning_attempt_output.tsv",
        ),
        "phase4_failures.tsv": _merge_table(
            current.get("phase4_failures.tsv", ()),
            candidate.get("phase4_failures.tsv", ()),
            key=_failure_key,
            name="phase4_failures.tsv",
        ),
    }
    _reconcile_counts(merged, evidence)
    return merged


def validate_tables(
    tables: Mapping[str, Sequence[Mapping[str, str]]], evidence: Mapping[str, Any]
) -> dict[str, list[dict[str, str]]]:
    """Run the accepted Stage 1 cross-table validator on merged rows."""
    try:
        return p4.validate_phase4_tables(
            genome_registry=tables["genome_registry.tsv"],
            input_genome_source=tables["input_genome_source.tsv"],
            binning_attempt_output=tables["binning_attempt_output.tsv"],
            phase4_failures=tables["phase4_failures.tsv"],
            canonical_samples=evidence["canonical_samples"],
            submission_samples=evidence["submission_samples"],
            binning_contexts=evidence["binning_contexts"],
            binning_attempts=evidence["binning_attempts"],
            sequence_objects=evidence["sequence_objects"],
            check_counts=False,
        )
    except p4.Phase4IdentityError as exc:
        raise Phase4PublisherError(str(exc)) from exc


def serialize_tsv(
    filename: str, rows: Sequence[Mapping[str, Any]]
) -> tuple[bytes, list[dict[str, str]]]:
    """Serialize one canonical TSV with exact headers, order, and one final LF."""
    schema = p4.SCHEMAS[filename]
    prepared = p4.validate_tsv_rows(schema, rows)
    primary_key = schema.unique_keys[0]
    prepared.sort(key=lambda row: tuple(row[column] for column in primary_key))
    lines = ["\t".join(schema.header)]
    for row in prepared:
        cells: list[str] = []
        for column in schema.header:
            value = row[column]
            if not isinstance(value, str):
                raise Phase4PublisherError(f"{filename} cell {column!r} is not text")
            for char in ("\t", "\r", "\n"):
                if char in value:
                    raise Phase4PublisherError(f"{filename} cell {column!r} has forbidden char")
            cells.append(value)
        lines.append("\t".join(cells))
    data = ("\n".join(lines) + "\n").encode("utf-8")
    return data, prepared


def _generation_payload(
    files: Mapping[str, bytes], rows: Mapping[str, Sequence[Mapping[str, str]]]
) -> dict[str, Any]:
    entries = []
    for path in sorted(files):
        data = files[path]
        entries.append(
            {
                "path": path,
                "sha256": p4.require_sha256(af.H_bytes(data), f"{path} sha256"),
                "byte_size": len(data),
                "rows": len(rows[path]),
            }
        )
    return {
        "complete": True,
        "contract_version": PUBLICATION_CONTRACT_VERSION,
        "identity_impl_version": af.IDENTITY_IMPL_VERSION,
        "af_cjson_version": af.AF_CJSON_VERSION,
        "af_label_version": af.AF_LABEL_VERSION,
        "normalization_version": af.AF_FASTA_VERSION,
        "files": entries,
    }


def generation_id_for(payload: Mapping[str, Any]) -> str:
    return p4.require_sha256(
        af.H([GENERATION_TAG, dict(payload)]), "generation_id"
    )


def build_manifest(
    files: Mapping[str, bytes], rows: Mapping[str, Sequence[Mapping[str, str]]]
) -> tuple[dict[str, Any], bytes, str]:
    payload = _generation_payload(files, rows)
    generation_id = generation_id_for(payload)
    manifest = dict(payload)
    manifest["generation_id"] = generation_id
    return manifest, _canonical_bytes(manifest) + b"\n", generation_id


def _validate_manifest(
    data: bytes, expected_generation_id: str | None = None
) -> tuple[dict[str, Any], dict[str, Any], str]:
    try:
        manifest = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise Phase4PublisherError(f"manifest is not valid JSON: {exc}") from exc
    if not isinstance(manifest, dict):
        raise Phase4PublisherError("manifest must be a JSON object")
    if _canonical_bytes(manifest) + b"\n" != data:
        raise Phase4PublisherError("manifest is not canonical AF-CJSON-1 with one LF")
    expected_fields = {
        "complete",
        "contract_version",
        "identity_impl_version",
        "af_cjson_version",
        "af_label_version",
        "normalization_version",
        "files",
        "generation_id",
    }
    if set(manifest) != expected_fields:
        raise Phase4PublisherError("manifest fields do not match the Stage 2 contract")
    if manifest["complete"] is not True:
        raise Phase4PublisherError("incomplete generation manifest")
    if manifest["contract_version"] != PUBLICATION_CONTRACT_VERSION:
        raise Phase4PublisherError("unsupported generation contract_version")
    if manifest["identity_impl_version"] != af.IDENTITY_IMPL_VERSION:
        raise Phase4PublisherError("generation identity implementation version mismatch")
    if manifest["af_cjson_version"] != af.AF_CJSON_VERSION:
        raise Phase4PublisherError("generation AF-CJSON version mismatch")
    if manifest["af_label_version"] != af.AF_LABEL_VERSION:
        raise Phase4PublisherError("generation AF-LABEL version mismatch")
    if manifest["normalization_version"] != af.AF_FASTA_VERSION:
        raise Phase4PublisherError("generation normalization version mismatch")
    files = manifest["files"]
    if not isinstance(files, list) or [entry.get("path") for entry in files] != list(TABLE_FILES):
        raise Phase4PublisherError("manifest files must be exactly the four TSVs in path order")
    for entry in files:
        if not isinstance(entry, dict) or set(entry) != {"path", "sha256", "byte_size", "rows"}:
            raise Phase4PublisherError("invalid manifest file entry")
        p4.require_sha256(entry["sha256"], f"{entry['path']} sha256")
        if not isinstance(entry["byte_size"], int) or isinstance(entry["byte_size"], bool):
            raise Phase4PublisherError(f"{entry['path']} byte_size must be an integer")
        if not isinstance(entry["rows"], int) or isinstance(entry["rows"], bool):
            raise Phase4PublisherError(f"{entry['path']} rows must be an integer")
    payload = {key: value for key, value in manifest.items() if key != "generation_id"}
    generation_id = generation_id_for(payload)
    if manifest["generation_id"] != generation_id:
        raise Phase4PublisherError("manifest generation_id does not match its payload")
    if expected_generation_id is not None and generation_id != expected_generation_id:
        raise Phase4PublisherError("generation directory ID does not match manifest")
    return manifest, payload, generation_id


def _parse_tsv_bytes(data: bytes, schema: af.TSVSchema, name: str) -> list[dict[str, str]]:
    if not data.endswith(b"\n") or data.endswith(b"\n\n"):
        raise Phase4PublisherError(f"{name} must have exactly one final LF")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise Phase4PublisherError(f"{name} is not UTF-8: {exc}") from exc
    if text.startswith("\ufeff") or "\r" in text:
        raise Phase4PublisherError(f"{name} has BOM or CR line endings")
    lines = text.split("\n")
    if lines[-1] != "":
        raise Phase4PublisherError(f"{name} has no final LF")
    rows = lines[1:-1]
    reader = csv.DictReader(io.StringIO(text), delimiter="\t")
    if tuple(reader.fieldnames or ()) != schema.header:
        raise Phase4PublisherError(f"{name} header does not match Stage 1 schema")
    parsed = [dict(row) for row in reader]
    if len(parsed) != len(rows):
        raise Phase4PublisherError(f"{name} row count mismatch")
    return parsed


def _validate_generation_dir(
    generation_dir: Path,
    *,
    evidence: Mapping[str, Any] | None = None,
    compare_bytes: Mapping[str, bytes] | None = None,
) -> dict[str, Any]:
    if not generation_dir.is_dir():
        raise Phase4PublisherError(f"generation does not exist: {generation_dir}")
    manifest_path = generation_dir / "manifest.json"
    if not manifest_path.is_file():
        raise Phase4PublisherError(f"manifest does not exist: {manifest_path}")
    manifest_data = manifest_path.read_bytes()
    expected_dir_id = (
        generation_dir.name if generation_dir.parent.name == "generations" else None
    )
    manifest, payload, generation_id = _validate_manifest(
        manifest_data, expected_dir_id
    )
    files: dict[str, bytes] = {}
    rows: dict[str, list[dict[str, str]]] = {}
    for entry in manifest["files"]:
        path = generation_dir / entry["path"]
        if not path.is_file():
            raise Phase4PublisherError(f"generation file missing: {path}")
        data = path.read_bytes()
        if af.H_bytes(data) != entry["sha256"]:
            raise Phase4PublisherError(f"generation file checksum mismatch: {path}")
        if len(data) != entry["byte_size"]:
            raise Phase4PublisherError(f"generation file byte size mismatch: {path}")
        parsed = _parse_tsv_bytes(data, p4.SCHEMAS[entry["path"]], str(path))
        if len(parsed) != entry["rows"]:
            raise Phase4PublisherError(f"generation file row count mismatch: {path}")
        if compare_bytes is not None and data != compare_bytes[entry["path"]]:
            raise Phase4PublisherError(f"generation file differs from staged bytes: {path}")
        files[entry["path"]] = data
        rows[entry["path"]] = parsed
    if compare_bytes is not None and manifest_data != compare_bytes["manifest.json"]:
        raise Phase4PublisherError("generation manifest differs from staged manifest")
    if evidence is not None:
        validate_tables(rows, evidence)
    return {
        "generation_id": generation_id,
        "generation_dir": generation_dir,
        "manifest": manifest,
        "payload": payload,
        "manifest_data": manifest_data,
        "files": files,
        "rows": rows,
    }


def _read_pointer_bytes(path: Path) -> bytes:
    """Read CURRENT once, rejecting symlinks and non-regular files."""
    if path.is_symlink() or not path.is_file():
        raise Phase4PublisherError("CURRENT must be a regular file, not a symlink")
    return path.read_bytes()


def _validate_pointer(data: bytes) -> dict[str, Any]:
    parsed = json.loads(data.decode("utf-8")) if data else {}
    if not isinstance(parsed, dict) or set(parsed) != POINTER_FIELDS:
        raise Phase4PublisherError("CURRENT pointer fields do not match the contract")
    _require_canonical_json_bytes(data, parsed, "CURRENT pointer")
    if parsed["pointer_version"] != CURRENT_POINTER_VERSION:
        raise Phase4PublisherError("unsupported CURRENT pointer_version")
    if parsed["contract_version"] != PUBLICATION_CONTRACT_VERSION:
        raise Phase4PublisherError("unsupported CURRENT contract_version")
    p4.require_sha256(parsed["generation_id"], "CURRENT generation_id")
    p4.require_sha256(parsed["manifest_sha256"], "CURRENT manifest_sha256")
    return parsed


def _pointer_bytes(generation_id: str, manifest_data: bytes) -> bytes:
    return _canonical_bytes(
        {
            "pointer_version": CURRENT_POINTER_VERSION,
            "contract_version": PUBLICATION_CONTRACT_VERSION,
            "generation_id": generation_id,
            "manifest_sha256": p4.require_sha256(
                af.H_bytes(manifest_data), "manifest_sha256"
            ),
        }
    ) + b"\n"


def _probe_root_lock(
    root: object,
    work_dir: object,
    output_dir: object,
    base_dir: object | None,
) -> None:
    """Preflight root locking outside the Phase 4 transaction.

    This uses a blocking probe so concurrent publishers can each confirm that
    the persistent root supports exclusive locks without racing on the
    non-blocking Phase 3 probe. It is only a capability check; the Phase 4
    publication lock remains the sole transaction lock.
    """
    base = p3.canonicalize_path(root, "identity_root", base_dir)
    if not base.is_dir():
        raise Phase4PublisherError(f"identity root does not exist or is not a directory: {base}")
    if not os.access(base, os.W_OK | os.X_OK):
        raise Phase4PublisherError(f"identity root is not writable: {base}")
    p3.require_isolated_identity_root(root, work_dir, output_dir, base_dir)
    probe = base / ".phase3-lock-probe"
    descriptor = os.open(probe, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        fcntl.flock(descriptor, fcntl.LOCK_UN)
    except OSError as exc:
        raise Phase4PublisherError(
            f"identity root does not support exclusive locking: {exc}"
        ) from exc
    finally:
        os.close(descriptor)
        probe.unlink(missing_ok=True)


def read_current_generation(
    root: object,
    *,
    evidence: Mapping[str, Any] | None = None,
    base_dir: object | None = None,
) -> dict[str, Any]:
    """Resolve CURRENT once and read only its immutable generation."""
    base = p3.require_identity_root(root, base_dir)
    phase4_dir = base / "v1" / "phase4"
    pointer_path = phase4_dir / "CURRENT"
    if not pointer_path.exists():
        raise Phase4PublisherError("CURRENT does not exist")
    pointer_data = _read_pointer_bytes(pointer_path)
    pointer = _validate_pointer(pointer_data)
    generation_dir = phase4_dir / "generations" / pointer["generation_id"]
    generation = _validate_generation_dir(generation_dir, evidence=evidence)
    if af.H_bytes(generation["manifest_data"]) != pointer["manifest_sha256"]:
        raise Phase4PublisherError("CURRENT manifest_sha256 mismatch")
    generation["pointer"] = pointer
    return generation


def _fsync_directory(path: Path) -> None:
    descriptor = os.open(path, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _write_fsynced(path: Path, data: bytes) -> None:
    with path.open("wb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())


def _call_hook(hooks: Mapping[str, Callable[[dict[str, Any]], None]], name: str, context: dict[str, Any]) -> None:
    hook = hooks.get(name)
    if hook is not None:
        hook(context)


def publish_generation(
    *,
    root: object,
    phase2_dir: object,
    phase3_dir: object,
    work_dir: object,
    output_dir: object,
    candidates: Mapping[str, Any],
    hooks: Mapping[str, Callable[[dict[str, Any]], None]] | None = None,
    trace: list[str] | None = None,
    base_dir: object | None = None,
) -> dict[str, Any]:
    """Publish one immutable Phase 4 generation under a single exclusive lock."""
    hooks = dict(hooks or {})
    events = trace if trace is not None else []
    base = p3.canonicalize_path(root, "identity_root", base_dir)
    phase4_dir = base / "v1" / "phase4"
    staging_root = phase4_dir / "staging"
    generations_dir = phase4_dir / "generations"
    staging_root.mkdir(parents=True, exist_ok=True)
    generations_dir.mkdir(parents=True, exist_ok=True)
    devices = {
        os.stat(path).st_dev for path in (phase4_dir, staging_root, generations_dir)
    }
    if len(devices) != 1:
        raise Phase4PublisherError("phase4 staging, generations, and CURRENT must share a filesystem")
    events.append("preflight_complete")
    _probe_root_lock(root, work_dir, output_dir, base_dir)

    lock_path = phase4_dir / ".phase4-publish.lock"
    descriptor = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
    staged_dir: Path | None = None
    generation_dir: Path | None = None
    pointer_temp: Path | None = None
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        events.append("lock_acquired")

        pointer_path = phase4_dir / "CURRENT"
        if pointer_path.exists():
            pointer = _validate_pointer(_read_pointer_bytes(pointer_path))
            current_id: str | None = pointer["generation_id"]
            current = _validate_generation_dir(
                generations_dir / current_id, evidence=None
            )
        else:
            current_id = None
            current = None
        events.append("current_read")

        evidence = load_evidence(
            root=base,
            phase2_dir=phase2_dir,
            phase3_dir=phase3_dir,
            base_dir=base_dir,
            validate_root=False,
        )
        events.append("evidence_loaded")
        candidate_tables = build_candidate_tables(candidates, evidence)
        current_tables = current["rows"] if current is not None else empty_tables()
        merged = merge_tables(current_tables, candidate_tables, evidence)
        validated = validate_tables(merged, evidence)
        events.append("merged_validated")

        serialized: dict[str, bytes] = {}
        validated_rows: dict[str, list[dict[str, str]]] = {}
        for filename in TABLE_FILES:
            data, rows = serialize_tsv(filename, validated[filename])
            serialized[filename] = data
            validated_rows[filename] = rows
        manifest, manifest_data, generation_id = build_manifest(serialized, validated_rows)
        serialized["manifest.json"] = manifest_data

        staged_dir = staging_root / f".stage-{uuid.uuid4().hex}"
        staged_dir.mkdir(parents=True, exist_ok=False)
        for filename, data in serialized.items():
            _write_fsynced(staged_dir / filename, data)
        _fsync_directory(staged_dir)
        staged_generation = _validate_generation_dir(
            staged_dir, evidence=evidence, compare_bytes=serialized
        )
        events.append("staged_fsynced")

        context = {
            "root": base,
            "phase4_dir": phase4_dir,
            "staging_dir": staged_dir,
            "generation_id": generation_id,
            "manifest": manifest,
            "manifest_data": manifest_data,
            "files": serialized,
            "generation_dir": generations_dir / generation_id,
        }
        _call_hook(hooks, "after_stage", context)

        generation_dir = generations_dir / generation_id
        reused = False
        if generation_dir.exists():
            _validate_generation_dir(
                generation_dir, evidence=evidence, compare_bytes=serialized
            )
            shutil.rmtree(staged_dir)
            staged_dir = None
            reused = True
        else:
            os.replace(staged_dir, generation_dir)
            staged_dir = None
            _fsync_directory(generations_dir)
            _fsync_directory(phase4_dir)
        events.append("generation_available")
        context["generation_dir"] = generation_dir
        _call_hook(hooks, "after_generation_publish", context)

        pointer_temp = phase4_dir / f".CURRENT.tmp-{uuid.uuid4().hex}"
        _write_fsynced(pointer_temp, _pointer_bytes(generation_id, manifest_data))
        events.append("pointer_temp_fsynced")
        _call_hook(hooks, "after_pointer_temp", context)
        os.replace(pointer_temp, pointer_path)
        pointer_temp = None
        _fsync_directory(phase4_dir)
        events.append("pointer_replaced")
        _call_hook(hooks, "after_pointer_replace", context)

        try:
            committed = read_current_generation(
                base, evidence=evidence, base_dir=base_dir
            )
        except Phase4PublisherError as exc:
            raise Phase4IntegrityError(
                f"post-commit generation verification failed: {exc}"
            ) from exc
        if committed["generation_id"] != generation_id:
            raise Phase4IntegrityError("committed generation does not match published generation")
        events.append("committed_verified")
        return {
            "generation_id": generation_id,
            "previous_generation_id": current_id,
            "reused": reused,
            "pointer": committed["pointer"],
            "result": staged_generation["generation_id"],
            "row_counts": {name: len(rows) for name, rows in validated_rows.items()},
        }
    except Phase4IntegrityError:
        raise
    except BaseException:
        if pointer_temp is not None:
            try:
                pointer_temp.unlink()
            except FileNotFoundError:
                pass
        if staged_dir is not None and staged_dir.exists():
            shutil.rmtree(staged_dir, ignore_errors=True)
        raise
    finally:
        try:
            fcntl.flock(descriptor, fcntl.LOCK_UN)
        finally:
            os.close(descriptor)


__all__ = [
    "Phase4IntegrityError",
    "Phase4PublisherError",
    "PUBLICATION_CONTRACT_VERSION",
    "TABLE_FILES",
    "build_candidate_tables",
    "build_manifest",
    "empty_tables",
    "generation_id_for",
    "load_evidence",
    "merge_tables",
    "publish_generation",
    "read_current_generation",
    "require_canonical_timestamp",
    "serialize_tsv",
    "submission_submitted_at",
    "validate_tables",
]
