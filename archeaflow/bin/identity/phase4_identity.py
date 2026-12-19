#!/usr/bin/env python3
"""Parent-owned Phase 4 canonical genome identity helpers.

Stage 1 scope: schema definitions, row builders, and validation only.  This
module composes the already-approved shared identity package unchanged; it
does not mint or reimplement any identity formula, publish generations, or
wire the workflow.
"""

from __future__ import annotations

import csv
import re
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

import archeaflow_identity as af
from archeaflow_identity.fasta import FASTAError
from archeaflow_identity.tsv import validate_tsv_rows

PHASE4_CONTRACT_VERSION = "phase4_identity_v1"

AF_FASTA_VERSION = af.AF_FASTA_VERSION
IDENTITY_IMPL_VERSION = af.IDENTITY_IMPL_VERSION

GENOME_KIND_MAG = "MAG_GENOME"
GENOME_KIND_INPUT = "INPUT_GENOME"
GENOME_KINDS = frozenset({GENOME_KIND_MAG, GENOME_KIND_INPUT})

IDENTITY_TAG_BY_KIND = {
    GENOME_KIND_MAG: "mag_genome_v1",
    GENOME_KIND_INPUT: "input_genome_v1",
}
KIND_BY_IDENTITY_TAG = {value: key for key, value in IDENTITY_TAG_BY_KIND.items()}

ELIGIBLE_INPUT_ROLES = frozenset({"FASTA", "ASSEMBLY"})
INELIGIBLE_INPUT_ROLES = frozenset({"R1", "R2"})
SOURCE_FIELD_TO_ROLE = {
    "short_reads_1": "R1",
    "short_reads_2": "R2",
    "fasta": "FASTA",
    "assembly": "ASSEMBLY",
}
ROLE_TO_SOURCE_FIELD = {role: field for field, role in SOURCE_FIELD_TO_ROLE.items()}

ALLOWED_BINNERS = frozenset(
    {"metabat2", "maxbin2", "concoct", "semibin2", "comebin", "metabinner"}
)
BINNING_STATUSES = frozenset({"SUCCESS", "ZERO_BINS", "FAILED", "SKIPPED"})

SUBJECT_KINDS = frozenset({"INPUT_GENOME_SOURCE", "BINNING_ATTEMPT_OUTPUT"})

FAILURE_CODES = frozenset(
    {
        "INELIGIBLE_ROLE",
        "INVALID_FASTA",
        "CONTENT_DIGEST_CONFLICT",
        "GENOME_ID_MISMATCH",
        "PROVENANCE_CONFLICT",
        "DUPLICATE_MAG_ID",
        "DUPLICATE_NATIVE_BIN_ID",
        "BINNER_EVIDENCE_MISSING",
        "BINNER_EVIDENCE_MISMATCH",
        "CONTEXT_MISMATCH",
        "COUNT_MISMATCH",
    }
)

PHASE3_SEQUENCE_OBJECT_HEADER = (
    "normalization_version",
    "content_digest",
    "object_path",
    "byte_size",
    "identity_impl_version",
    "created_at",
)

GENOME_REGISTRY_SCHEMA = af.TSVSchema(
    filename="genome_registry.tsv",
    header=(
        "genome_id",
        "genome_kind",
        "identity_tag",
        "normalization_version",
        "content_digest",
        "identity_scope_id",
        "sample_id",
        "binning_context_id",
        "identity_impl_version",
        "created_at",
    ),
    unique_keys=(
        ("genome_id",),
        ("genome_kind", "identity_scope_id", "content_digest"),
    ),
)

INPUT_GENOME_SOURCE_SCHEMA = af.TSVSchema(
    filename="input_genome_source.tsv",
    header=(
        "submission_id",
        "sample_id",
        "slot_token",
        "role",
        "source_field",
        "genome_id",
        "envelope_content_digest",
        "media_type",
        "request_digest",
        "params_digest",
        "identity_impl_version",
        "created_at",
    ),
    unique_keys=(("submission_id", "sample_id", "slot_token"),),
)

BINNING_ATTEMPT_OUTPUT_SCHEMA = af.TSVSchema(
    filename="binning_attempt_output.tsv",
    header=(
        "binning_attempt_id",
        "submission_id",
        "mag_id",
        "native_bin_id",
        "binner",
        "genome_id",
        "normalization_version",
        "content_digest",
        "raw_sha256",
        "identity_impl_version",
        "created_at",
    ),
    unique_keys=(("binning_attempt_id", "mag_id"),),
)

PHASE4_FAILURES_SCHEMA = af.TSVSchema(
    filename="phase4_failures.tsv",
    header=(
        "subject_kind",
        "submission_id",
        "sample_id",
        "slot_token",
        "binning_attempt_id",
        "mag_id",
        "native_bin_id",
        "binner",
        "failure_code",
        "failure_message",
        "expected_value",
        "observed_value",
        "created_at",
    ),
    unique_keys=(
        (
            "subject_kind",
            "submission_id",
            "slot_token",
            "binning_attempt_id",
            "mag_id",
            "binner",
            "native_bin_id",
            "failure_code",
        ),
    ),
)

SCHEMAS = {
    schema.filename: schema
    for schema in (
        GENOME_REGISTRY_SCHEMA,
        INPUT_GENOME_SOURCE_SCHEMA,
        BINNING_ATTEMPT_OUTPUT_SCHEMA,
        PHASE4_FAILURES_SCHEMA,
    )
}

_HEX_RE = re.compile(r"^[0-9a-f]{64}$")
_INDEXED_SLOT_RE = re.compile(r"^(?:genome|assembly|lane)-[1-9][0-9]*$")


class Phase4IdentityError(RuntimeError):
    """Raised when Phase 4 identity inputs or relationships are invalid."""


def _require_text(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise Phase4IdentityError(f"{name} must be a non-empty string")
    for char in ("\t", "\r", "\n"):
        if char in value:
            raise Phase4IdentityError(f"{name} must not contain tabs or newlines")
    return value


def require_sha256(value: Any, name: str) -> str:
    """Return *value* after enforcing lowercase 64-hex SHA-256 syntax."""
    if not isinstance(value, str) or not _HEX_RE.fullmatch(value):
        raise Phase4IdentityError(f"{name} must be a lowercase 64-character hexadecimal SHA-256")
    return value


def require_submission(value: Any, name: str = "submission_id") -> str:
    """Return a canonical UUIDv4 submission identifier."""
    try:
        af.require_submission_id(value)
    except (af.IdentityError, TypeError, ValueError) as exc:
        raise Phase4IdentityError(f"invalid {name}: {exc}") from exc
    return value


def normalize_fasta_content(data: bytes) -> tuple[bytes, str]:
    """Return AF-FASTA-1 normalized bytes and their raw SHA-256 digest."""
    if type(data) is not bytes:
        raise Phase4IdentityError("FASTA content must be bytes")
    try:
        normalized = af.normalize_fasta(data)
    except (FASTAError, TypeError, ValueError) as exc:
        raise Phase4IdentityError(f"invalid FASTA content: {exc}") from exc
    return normalized, require_sha256(af.H_bytes(normalized), "content_digest")


def derive_input_genome_identity(fasta_bytes: bytes, sample_id: str) -> tuple[str, str]:
    """Return (normalized content digest, canonical input genome ID)."""
    sample_id = require_sha256(sample_id, "sample_id")
    _, content_digest = normalize_fasta_content(fasta_bytes)
    genome_id = af.input_genome_id(sample_id, content_digest)
    return content_digest, require_sha256(genome_id, "genome_id")


def derive_mag_genome_identity(
    fasta_bytes: bytes, binning_context_id: str
) -> tuple[str, str]:
    """Return (normalized content digest, canonical MAG genome ID)."""
    binning_context_id = require_sha256(
        binning_context_id, "binning_context_id"
    )
    _, content_digest = normalize_fasta_content(fasta_bytes)
    genome_id = af.mag_genome_id(binning_context_id, content_digest)
    return content_digest, require_sha256(genome_id, "genome_id")


def load_sequence_object_index(
    path: str | Path,
) -> dict[tuple[str, str], dict[str, str]]:
    """Load a Phase 3 ``sequence_object.tsv`` into a keyed index."""
    source = Path(path)
    with source.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle, delimiter="\t")
        if tuple(reader.fieldnames or ()) != PHASE3_SEQUENCE_OBJECT_HEADER:
            raise Phase4IdentityError(
                f"{source}: expected Phase 3 sequence_object.tsv header "
                f"{PHASE3_SEQUENCE_OBJECT_HEADER!r}, got {tuple(reader.fieldnames or ())!r}"
            )
        index: dict[tuple[str, str], dict[str, str]] = {}
        for line_number, row in enumerate(reader, start=2):
            normalization = _require_text(
                row.get("normalization_version"),
                f"{source}:{line_number} normalization_version",
            )
            digest = require_sha256(
                row.get("content_digest"), f"{source}:{line_number} content_digest"
            )
            key = (normalization, digest)
            if key in index:
                raise Phase4IdentityError(f"{source}:{line_number}: duplicate sequence object {key!r}")
            index[key] = {column: row[column] for column in PHASE3_SEQUENCE_OBJECT_HEADER}
    return index


def _sequence_object_index(sequence_objects: Any) -> dict[tuple[str, str], dict[str, str]]:
    if isinstance(sequence_objects, (str, Path)):
        return load_sequence_object_index(sequence_objects)
    if not isinstance(sequence_objects, Mapping):
        raise Phase4IdentityError("sequence_objects must be a path or mapping")
    index: dict[tuple[str, str], dict[str, str]] = {}
    for key, row in sequence_objects.items():
        if isinstance(key, tuple) and len(key) == 2:
            normalization, digest = key
        else:
            normalization, digest = AF_FASTA_VERSION, key
        normalization = _require_text(normalization, "normalization_version")
        digest = require_sha256(digest, "content_digest")
        if not isinstance(row, Mapping):
            raise Phase4IdentityError("sequence object row must be a mapping")
        index[(normalization, digest)] = dict(row)
    return index


def require_sequence_object(
    sequence_objects: Any,
    content_digest: str,
    normalization_version: str = AF_FASTA_VERSION,
) -> Mapping[str, str]:
    """Require that the normalized content object is already published."""
    content_digest = require_sha256(content_digest, "content_digest")
    normalization_version = _require_text(normalization_version, "normalization_version")
    index = _sequence_object_index(sequence_objects)
    key = (normalization_version, content_digest)
    if key not in index:
        raise Phase4IdentityError(f"missing Phase 3 sequence object {key!r}")
    return index[key]


def _sample_set(canonical_samples: Any) -> frozenset[str]:
    if isinstance(canonical_samples, Mapping):
        values: Iterable[Any] = canonical_samples.keys()
    elif isinstance(canonical_samples, (str, bytes)) or not isinstance(canonical_samples, Iterable):
        raise Phase4IdentityError("canonical_samples must be a collection of sample IDs")
    else:
        values = canonical_samples
    return frozenset(
        require_sha256(sample_id, "sample_id") for sample_id in values
    )


def require_canonical_sample(sample_id: str, canonical_samples: Any) -> str:
    sample_id = require_sha256(sample_id, "sample_id")
    if sample_id not in _sample_set(canonical_samples):
        raise Phase4IdentityError(f"sample_id {sample_id!r} is not a canonical sample identity")
    return sample_id


def _submission_sample_set(submission_samples: Any) -> frozenset[tuple[str, str]]:
    pairs: set[tuple[str, str]] = set()
    if isinstance(submission_samples, Mapping):
        iterable: Iterable[Any] = (
            (submission_id, sample_id)
            for submission_id, samples in submission_samples.items()
            for sample_id in samples
        )
    elif isinstance(submission_samples, (str, bytes)) or not isinstance(
        submission_samples, Iterable
    ):
        raise Phase4IdentityError("submission_samples must be a collection of pairs")
    else:
        iterable = submission_samples
    for item in iterable:
        if isinstance(item, Mapping):
            submission_id = item.get("submission_id")
            sample_id = item.get("sample_id")
        elif isinstance(item, Sequence) and len(item) == 2:
            submission_id, sample_id = item
        else:
            raise Phase4IdentityError("submission_samples entries must be pairs or mappings")
        pairs.add(
            (
                require_submission(submission_id),
                require_sha256(sample_id, "sample_id"),
            )
        )
    return frozenset(pairs)


def require_submission_sample(
    submission_id: str, sample_id: str, submission_samples: Any
) -> tuple[str, str]:
    submission_id = require_submission(submission_id)
    sample_id = require_sha256(sample_id, "sample_id")
    if (submission_id, sample_id) not in _submission_sample_set(submission_samples):
        raise Phase4IdentityError(
            f"submission/sample pair {(submission_id, sample_id)!r} is not declared"
        )
    return submission_id, sample_id


def _context_index(binning_contexts: Any) -> Mapping[str, Mapping[str, str]]:
    if not isinstance(binning_contexts, Mapping):
        raise Phase4IdentityError("binning_contexts must be a mapping keyed by binning_context_id")
    return binning_contexts


def _attempt_index(binning_attempts: Any) -> Mapping[str, Mapping[str, str]]:
    if not isinstance(binning_attempts, Mapping):
        raise Phase4IdentityError("binning_attempts must be a mapping keyed by binning_attempt_id")
    return binning_attempts


def _registry_index(genome_registry_rows: Any) -> dict[str, Mapping[str, str]]:
    if isinstance(genome_registry_rows, Mapping):
        values: Iterable[Any] = genome_registry_rows.values()
    elif isinstance(genome_registry_rows, (str, bytes)) or not isinstance(
        genome_registry_rows, Iterable
    ):
        raise Phase4IdentityError("genome_registry_rows must be rows or a mapping")
    else:
        values = genome_registry_rows
    index: dict[str, Mapping[str, str]] = {}
    for row in values:
        if not isinstance(row, Mapping):
            raise Phase4IdentityError("genome registry row must be a mapping")
        genome_id = require_sha256(row.get("genome_id"), "genome_id")
        if genome_id in index:
            raise Phase4IdentityError(f"duplicate genome registry row {genome_id!r}")
        index[genome_id] = row
    return index


def expected_slot_token(role: str, entry_index: int = 1, entry_count: int = 1) -> str:
    """Return the Phase 2 stable slot token for an input role."""
    role = _require_text(role, "role")
    if not isinstance(entry_index, int) or isinstance(entry_index, bool) or entry_index < 1:
        raise Phase4IdentityError("entry_index must be a positive integer")
    if not isinstance(entry_count, int) or isinstance(entry_count, bool) or entry_count < 1:
        raise Phase4IdentityError("entry_count must be a positive integer")
    if entry_index > entry_count:
        raise Phase4IdentityError("entry_index cannot exceed entry_count")
    if entry_count == 1:
        return "assembly" if role == "ASSEMBLY" else "default"
    if role in {"R1", "R2"}:
        return f"lane-{entry_index}"
    if role == "FASTA":
        return f"genome-{entry_index}"
    if role == "ASSEMBLY":
        return f"assembly-{entry_index}"
    raise Phase4IdentityError(f"unsupported input role {role!r}")


def _validate_genome_registry_row(
    row: Mapping[str, str],
    *,
    canonical_samples: Any,
    binning_contexts: Any,
    sequence_objects: Any,
) -> None:
    genome_kind = _require_text(row.get("genome_kind"), "genome_kind")
    if genome_kind not in GENOME_KINDS:
        raise Phase4IdentityError(f"unsupported genome_kind {genome_kind!r}")

    expected_tag = IDENTITY_TAG_BY_KIND[genome_kind]
    if row.get("identity_tag") != expected_tag:
        raise Phase4IdentityError(
            f"identity_tag must be {expected_tag!r} for {genome_kind}"
        )
    if row.get("normalization_version") != AF_FASTA_VERSION:
        raise Phase4IdentityError(f"normalization_version must be {AF_FASTA_VERSION!r}")
    if row.get("identity_impl_version") != IDENTITY_IMPL_VERSION:
        raise Phase4IdentityError(
            f"identity_impl_version must be {IDENTITY_IMPL_VERSION!r}"
        )
    _require_text(row.get("created_at"), "created_at")

    genome_id = require_sha256(row.get("genome_id"), "genome_id")
    content_digest = require_sha256(row.get("content_digest"), "content_digest")
    sample_id = require_canonical_sample(row.get("sample_id"), canonical_samples)
    context_id = row.get("binning_context_id") or ""

    if genome_kind == GENOME_KIND_MAG:
        context_id = require_sha256(context_id, "binning_context_id")
        if row.get("identity_scope_id") != context_id:
            raise Phase4IdentityError("MAG identity_scope_id must equal binning_context_id")
        contexts = _context_index(binning_contexts)
        context = contexts.get(context_id)
        if context is None:
            raise Phase4IdentityError(f"unknown binning context {context_id!r}")
        if context.get("sample_id") != sample_id:
            raise Phase4IdentityError("MAG sample_id does not match its binning context")
        expected_id = af.mag_genome_id(context_id, content_digest)
    else:
        if context_id:
            raise Phase4IdentityError("INPUT_GENOME must have an empty binning_context_id")
        if row.get("identity_scope_id") != sample_id:
            raise Phase4IdentityError("INPUT_GENOME identity_scope_id must equal sample_id")
        expected_id = af.input_genome_id(sample_id, content_digest)

    require_sequence_object(sequence_objects, content_digest)
    if genome_id != require_sha256(expected_id, "recomputed genome_id"):
        raise Phase4IdentityError("genome_id does not match the accepted identity formula")


def build_genome_registry_row(
    *,
    genome_kind: str,
    content_digest: str,
    sample_id: str,
    created_at: str,
    canonical_samples: Any,
    sequence_objects: Any,
    binning_context_id: str = "",
    binning_contexts: Any | None = None,
) -> dict[str, str]:
    """Build one validated genome registry row."""
    genome_kind = _require_text(genome_kind, "genome_kind")
    if genome_kind not in GENOME_KINDS:
        raise Phase4IdentityError(f"unsupported genome_kind {genome_kind!r}")
    content_digest = require_sha256(content_digest, "content_digest")
    sample_id = require_canonical_sample(sample_id, canonical_samples)
    created_at = _require_text(created_at, "created_at")

    if genome_kind == GENOME_KIND_MAG:
        binning_context_id = require_sha256(binning_context_id, "binning_context_id")
        genome_id = af.mag_genome_id(binning_context_id, content_digest)
        scope_id = binning_context_id
    else:
        if binning_context_id:
            raise Phase4IdentityError("INPUT_GENOME must have an empty binning_context_id")
        genome_id = af.input_genome_id(sample_id, content_digest)
        scope_id = sample_id
        binning_context_id = ""

    row = {
        "genome_id": require_sha256(genome_id, "genome_id"),
        "genome_kind": genome_kind,
        "identity_tag": IDENTITY_TAG_BY_KIND[genome_kind],
        "normalization_version": AF_FASTA_VERSION,
        "content_digest": content_digest,
        "identity_scope_id": require_sha256(scope_id, "identity_scope_id"),
        "sample_id": sample_id,
        "binning_context_id": binning_context_id,
        "identity_impl_version": IDENTITY_IMPL_VERSION,
        "created_at": created_at,
    }
    _validate_genome_registry_row(
        row,
        canonical_samples=canonical_samples,
        binning_contexts=binning_contexts or {},
        sequence_objects=sequence_objects,
    )
    return row


def validate_genome_registry_rows(
    rows: Sequence[Mapping[str, Any]],
    *,
    canonical_samples: Any,
    binning_contexts: Any,
    sequence_objects: Any,
) -> list[dict[str, str]]:
    """Validate schema, uniqueness, domains, and formula IDs for registry rows."""
    prepared = validate_tsv_rows(GENOME_REGISTRY_SCHEMA, rows)
    for row in prepared:
        _validate_genome_registry_row(
            row,
            canonical_samples=canonical_samples,
            binning_contexts=binning_contexts,
            sequence_objects=sequence_objects,
        )
    return prepared


def _require_input_slot_token(role: str, value: Any) -> str:
    slot_token = _require_text(value, "slot_token")
    single_token = "default" if role == "FASTA" else "assembly"
    indexed_prefix = "genome-" if role == "FASTA" else "assembly-"
    if slot_token != single_token and not (
        slot_token.startswith(indexed_prefix) and _INDEXED_SLOT_RE.fullmatch(slot_token)
    ):
        raise Phase4IdentityError(
            f"slot_token {slot_token!r} is not a stable Phase 2 token for role {role!r}"
        )
    return slot_token


def _validate_input_genome_source_row(
    row: Mapping[str, str],
    *,
    submission_samples: Any,
    registry_rows: Any,
) -> None:
    role = _require_text(row.get("role"), "role")
    if role not in ELIGIBLE_INPUT_ROLES:
        raise Phase4IdentityError(f"role {role!r} is not eligible for input genome registration")
    source_field = _require_text(row.get("source_field"), "source_field")
    if ROLE_TO_SOURCE_FIELD.get(role) != source_field:
        raise Phase4IdentityError(
            f"source_field {source_field!r} does not match role {role!r}"
        )
    require_submission_sample(row.get("submission_id"), row.get("sample_id"), submission_samples)
    _require_input_slot_token(role, row.get("slot_token"))
    _require_text(row.get("media_type"), "media_type")
    require_sha256(row.get("envelope_content_digest"), "envelope_content_digest")
    require_sha256(row.get("request_digest"), "request_digest")
    require_sha256(row.get("params_digest"), "params_digest")
    if row.get("identity_impl_version") != IDENTITY_IMPL_VERSION:
        raise Phase4IdentityError("identity_impl_version mismatch")
    _require_text(row.get("created_at"), "created_at")

    genome_id = require_sha256(row.get("genome_id"), "genome_id")
    registry = _registry_index(registry_rows)
    genome_row = registry.get(genome_id)
    if genome_row is None:
        raise Phase4IdentityError(f"unknown genome_id {genome_id!r}")
    if genome_row.get("genome_kind") != GENOME_KIND_INPUT:
        raise Phase4IdentityError("input genome observation must reference an INPUT_GENOME")
    if genome_row.get("sample_id") != row.get("sample_id"):
        raise Phase4IdentityError("input genome observation sample does not match its registry row")


def build_input_genome_source_row(
    *,
    submission_id: str,
    sample_id: str,
    role: str,
    genome_id: str,
    envelope_content_digest: str,
    media_type: str,
    request_digest: str,
    params_digest: str,
    created_at: str,
    submission_samples: Any,
    genome_registry_rows: Any,
    source_field: str | None = None,
    slot_token: str | None = None,
    entry_index: int = 1,
    entry_count: int = 1,
) -> dict[str, str]:
    """Build one validated input-genome observation row."""
    role = _require_text(role, "role")
    if role not in ELIGIBLE_INPUT_ROLES:
        raise Phase4IdentityError(f"role {role!r} is not eligible for input genome registration")
    source_field = source_field or ROLE_TO_SOURCE_FIELD[role]
    expected_source_field = ROLE_TO_SOURCE_FIELD[role]
    if source_field != expected_source_field:
        raise Phase4IdentityError(
            f"source_field {source_field!r} does not match role {role!r}"
        )
    slot_token = slot_token or expected_slot_token(role, entry_index, entry_count)
    if slot_token != expected_slot_token(role, entry_index, entry_count):
        raise Phase4IdentityError(
            f"slot_token {slot_token!r} does not match the Phase 2 stable token "
            f"{expected_slot_token(role, entry_index, entry_count)!r}"
        )

    row = {
        "submission_id": require_submission(submission_id),
        "sample_id": require_sha256(sample_id, "sample_id"),
        "slot_token": _require_text(slot_token, "slot_token"),
        "role": role,
        "source_field": source_field,
        "genome_id": require_sha256(genome_id, "genome_id"),
        "envelope_content_digest": require_sha256(
            envelope_content_digest, "envelope_content_digest"
        ),
        "media_type": _require_text(media_type, "media_type"),
        "request_digest": require_sha256(request_digest, "request_digest"),
        "params_digest": require_sha256(params_digest, "params_digest"),
        "identity_impl_version": IDENTITY_IMPL_VERSION,
        "created_at": _require_text(created_at, "created_at"),
    }
    validate_input_genome_source_rows(
        [row],
        submission_samples=submission_samples,
        genome_registry_rows=genome_registry_rows,
    )
    return row


def validate_input_genome_source_rows(
    rows: Sequence[Mapping[str, Any]],
    *,
    submission_samples: Any,
    genome_registry_rows: Any,
) -> list[dict[str, str]]:
    """Validate input-genome observation schema, keys, and relationships."""
    prepared = validate_tsv_rows(INPUT_GENOME_SOURCE_SCHEMA, rows)
    for row in prepared:
        _validate_input_genome_source_row(
            row,
            submission_samples=submission_samples,
            registry_rows=genome_registry_rows,
        )
    return prepared


def _validate_binning_attempt_output_row(
    row: Mapping[str, str],
    *,
    genome_registry_rows: Any,
    binning_attempts: Any,
    binning_contexts: Any,
    sequence_objects: Any,
    canonical_samples: Any,
) -> None:
    attempt_id = require_sha256(row.get("binning_attempt_id"), "binning_attempt_id")
    attempts = _attempt_index(binning_attempts)
    attempt = attempts.get(attempt_id)
    if attempt is None:
        raise Phase4IdentityError(f"unknown binning attempt {attempt_id!r}")
    if row.get("submission_id") != attempt.get("submission_id"):
        raise Phase4IdentityError("binning output submission_id does not match its attempt")
    require_submission(row.get("submission_id"))

    context_id = require_sha256(attempt.get("binning_context_id"), "attempt binning_context_id")
    contexts = _context_index(binning_contexts)
    context = contexts.get(context_id)
    if context is None:
        raise Phase4IdentityError(f"unknown binning context {context_id!r}")
    sample_id = require_canonical_sample(context.get("sample_id"), canonical_samples)
    if attempt.get("sample_id") != sample_id:
        raise Phase4IdentityError("binning attempt sample does not match its context")

    _require_text(row.get("mag_id"), "mag_id")
    binner = _require_text(row.get("binner"), "binner")
    if binner not in ALLOWED_BINNERS:
        raise Phase4IdentityError(f"unsupported binner {binner!r}")
    if row.get("native_bin_id"):
        _require_text(row.get("native_bin_id"), "native_bin_id")

    content_digest = require_sha256(row.get("content_digest"), "content_digest")
    require_sha256(row.get("raw_sha256"), "raw_sha256")
    if row.get("normalization_version") != AF_FASTA_VERSION:
        raise Phase4IdentityError(f"normalization_version must be {AF_FASTA_VERSION!r}")
    if row.get("identity_impl_version") != IDENTITY_IMPL_VERSION:
        raise Phase4IdentityError("identity_impl_version mismatch")
    _require_text(row.get("created_at"), "created_at")
    require_sequence_object(sequence_objects, content_digest)

    genome_id = require_sha256(row.get("genome_id"), "genome_id")
    registry = _registry_index(genome_registry_rows)
    genome_row = registry.get(genome_id)
    if genome_row is None:
        raise Phase4IdentityError(f"unknown genome_id {genome_id!r}")
    if genome_row.get("genome_kind") != GENOME_KIND_MAG:
        raise Phase4IdentityError("binning output must reference a MAG_GENOME")
    if genome_row.get("binning_context_id") != context_id:
        raise Phase4IdentityError("registry genome context does not match the binning attempt")
    expected_id = af.mag_genome_id(context_id, content_digest)
    if genome_id != require_sha256(expected_id, "recomputed genome_id"):
        raise Phase4IdentityError("MAG genome_id does not match the accepted identity formula")


def validate_binning_attempt_output_rows(
    rows: Sequence[Mapping[str, Any]],
    *,
    genome_registry_rows: Any,
    binning_attempts: Any,
    binning_contexts: Any,
    sequence_objects: Any,
    canonical_samples: Any,
    check_counts: bool = True,
) -> list[dict[str, str]]:
    """Validate binning output schema, uniqueness, lineage, and counts."""
    prepared = validate_tsv_rows(BINNING_ATTEMPT_OUTPUT_SCHEMA, rows)

    scoped_native_ids: set[tuple[str, str, str]] = set()
    for row in prepared:
        native_bin_id = row.get("native_bin_id") or ""
        if native_bin_id:
            key = (row["binning_attempt_id"], row["binner"], native_bin_id)
            if key in scoped_native_ids:
                raise Phase4IdentityError(f"duplicate binner-scoped native bin ID {key!r}")
            scoped_native_ids.add(key)

    for row in prepared:
        _validate_binning_attempt_output_row(
            row,
            genome_registry_rows=genome_registry_rows,
            binning_attempts=binning_attempts,
            binning_contexts=binning_contexts,
            sequence_objects=sequence_objects,
            canonical_samples=canonical_samples,
        )

    if check_counts:
        attempts = _attempt_index(binning_attempts)
        counts: dict[str, int] = {}
        for row in prepared:
            counts[row["binning_attempt_id"]] = counts.get(row["binning_attempt_id"], 0) + 1
        for attempt_id, attempt in attempts.items():
            status = _require_text(attempt.get("binning_status"), "binning_status")
            if status not in BINNING_STATUSES:
                raise Phase4IdentityError(f"unsupported binning status {status!r}")
            observed = counts.get(attempt_id, 0)
            if status == "SUCCESS":
                raw_count = attempt.get("recovered_bin_count")
                if isinstance(raw_count, bool) or not isinstance(raw_count, (int, str)):
                    raise Phase4IdentityError("SUCCESS attempt has invalid recovered_bin_count")
                expected = int(raw_count)
                if expected < 1:
                    raise Phase4IdentityError("SUCCESS attempt requires at least one bin")
                if observed != expected:
                    raise Phase4IdentityError(
                        f"SUCCESS attempt {attempt_id!r} has {observed} accepted observations, "
                        f"expected {expected}"
                    )
            elif observed:
                raise Phase4IdentityError(
                    f"{status} attempt {attempt_id!r} must have zero accepted observations"
                )
    return prepared


def build_binning_attempt_output_rows(
    *,
    binning_attempt_id: str,
    submission_id: str,
    mag_id: str,
    native_bin_id: str,
    binner: str,
    fasta_bytes: bytes,
    created_at: str,
    binning_attempts: Any,
    binning_contexts: Any,
    sequence_objects: Any,
    canonical_samples: Any,
    submission_samples: Any | None = None,
) -> tuple[dict[str, str], dict[str, str]]:
    """Build validated (registry row, output row) for one accepted MAG bin."""
    attempt_id = require_sha256(binning_attempt_id, "binning_attempt_id")
    attempt = _attempt_index(binning_attempts).get(attempt_id)
    if attempt is None:
        raise Phase4IdentityError(f"unknown binning attempt {attempt_id!r}")
    submission_id = require_submission(submission_id)
    if attempt.get("submission_id") != submission_id:
        raise Phase4IdentityError("submission_id does not match the binning attempt")
    context_id = require_sha256(attempt.get("binning_context_id"), "attempt binning_context_id")
    context = _context_index(binning_contexts).get(context_id)
    if context is None:
        raise Phase4IdentityError(f"unknown binning context {context_id!r}")
    sample_id = require_canonical_sample(context.get("sample_id"), canonical_samples)
    if submission_samples is not None:
        require_submission_sample(submission_id, sample_id, submission_samples)

    raw_sha256 = require_sha256(af.H_bytes(fasta_bytes), "raw_sha256")
    content_digest, genome_id = derive_mag_genome_identity(fasta_bytes, context_id)
    registry_row = build_genome_registry_row(
        genome_kind=GENOME_KIND_MAG,
        content_digest=content_digest,
        sample_id=sample_id,
        created_at=created_at,
        canonical_samples=canonical_samples,
        sequence_objects=sequence_objects,
        binning_context_id=context_id,
        binning_contexts=binning_contexts,
    )
    output_row = {
        "binning_attempt_id": attempt_id,
        "submission_id": submission_id,
        "mag_id": _require_text(mag_id, "mag_id"),
        "native_bin_id": _require_text(native_bin_id, "native_bin_id"),
        "binner": _require_text(binner, "binner"),
        "genome_id": genome_id,
        "normalization_version": AF_FASTA_VERSION,
        "content_digest": content_digest,
        "raw_sha256": raw_sha256,
        "identity_impl_version": IDENTITY_IMPL_VERSION,
        "created_at": _require_text(created_at, "created_at"),
    }
    validate_binning_attempt_output_rows(
        [output_row],
        genome_registry_rows=[registry_row],
        binning_attempts=binning_attempts,
        binning_contexts=binning_contexts,
        sequence_objects=sequence_objects,
        canonical_samples=canonical_samples,
        check_counts=False,
    )
    return registry_row, output_row


def validate_phase4_failure_rows(
    rows: Sequence[Mapping[str, Any]],
    *,
    binning_attempts: Any | None = None,
) -> list[dict[str, str]]:
    """Validate the phase4 failure summary schema and vocabulary."""
    prepared = validate_tsv_rows(PHASE4_FAILURES_SCHEMA, rows)
    attempts = _attempt_index(binning_attempts) if binning_attempts is not None else {}
    for row in prepared:
        subject_kind = _require_text(row.get("subject_kind"), "subject_kind")
        if subject_kind not in SUBJECT_KINDS:
            raise Phase4IdentityError(f"unsupported subject_kind {subject_kind!r}")
        code = _require_text(row.get("failure_code"), "failure_code")
        if code not in FAILURE_CODES:
            raise Phase4IdentityError(f"unsupported failure_code {code!r}")
        _require_text(row.get("failure_message"), "failure_message")
        _require_text(row.get("created_at"), "created_at")
        require_submission(row.get("submission_id"))

        sample_id = row.get("sample_id") or ""
        if subject_kind == "INPUT_GENOME_SOURCE":
            if not sample_id:
                raise Phase4IdentityError("input failure rows require sample_id")
            require_sha256(sample_id, "sample_id")
            _require_text(row.get("slot_token"), "slot_token")
            if row.get("binning_attempt_id"):
                raise Phase4IdentityError("input failure rows must not declare binning_attempt_id")
        else:
            attempt_id = require_sha256(row.get("binning_attempt_id"), "binning_attempt_id")
            if attempts:
                attempt = attempts.get(attempt_id)
                if attempt is None:
                    raise Phase4IdentityError(f"unknown binning attempt {attempt_id!r}")
                if not sample_id:
                    row["sample_id"] = str(attempt.get("sample_id") or "")
            if row.get("slot_token"):
                raise Phase4IdentityError("binning failure rows must not declare slot_token")
    return prepared


def validate_phase4_tables(
    *,
    genome_registry: Sequence[Mapping[str, Any]],
    input_genome_source: Sequence[Mapping[str, Any]] = (),
    binning_attempt_output: Sequence[Mapping[str, Any]] = (),
    phase4_failures: Sequence[Mapping[str, Any]] = (),
    canonical_samples: Any,
    submission_samples: Any,
    binning_contexts: Any,
    binning_attempts: Any,
    sequence_objects: Any,
    check_counts: bool = True,
) -> dict[str, list[dict[str, str]]]:
    """Validate all Stage 1 Phase 4 tables and their cross-references."""
    registry = validate_genome_registry_rows(
        genome_registry,
        canonical_samples=canonical_samples,
        binning_contexts=binning_contexts,
        sequence_objects=sequence_objects,
    )
    inputs = validate_input_genome_source_rows(
        input_genome_source,
        submission_samples=submission_samples,
        genome_registry_rows=registry,
    )
    outputs = validate_binning_attempt_output_rows(
        binning_attempt_output,
        genome_registry_rows=registry,
        binning_attempts=binning_attempts,
        binning_contexts=binning_contexts,
        sequence_objects=sequence_objects,
        canonical_samples=canonical_samples,
        check_counts=check_counts,
    )
    failures = validate_phase4_failure_rows(
        phase4_failures, binning_attempts=binning_attempts
    )

    accepted_output_keys = {
        (row["binning_attempt_id"], row["mag_id"]) for row in outputs
    }
    failed_attempts = {
        row["binning_attempt_id"]
        for row in failures
        if row["subject_kind"] == "BINNING_ATTEMPT_OUTPUT"
        and row.get("binning_attempt_id")
    }
    for row in outputs:
        if row["binning_attempt_id"] in failed_attempts:
            raise Phase4IdentityError(
                f"failed binning attempt {row['binning_attempt_id']!r} has accepted output"
            )
    for failure in failures:
        if failure["subject_kind"] != "BINNING_ATTEMPT_OUTPUT":
            continue
        key = (failure.get("binning_attempt_id") or "", failure.get("mag_id") or "")
        if key in accepted_output_keys:
            raise Phase4IdentityError(
                f"failure row overlaps accepted binning output {key!r}"
            )

    return {
        GENOME_REGISTRY_SCHEMA.filename: registry,
        INPUT_GENOME_SOURCE_SCHEMA.filename: inputs,
        BINNING_ATTEMPT_OUTPUT_SCHEMA.filename: outputs,
        PHASE4_FAILURES_SCHEMA.filename: failures,
    }


__all__ = [
    "AF_FASTA_VERSION",
    "ALLOWED_BINNERS",
    "BINNING_ATTEMPT_OUTPUT_SCHEMA",
    "BINNING_STATUSES",
    "ELIGIBLE_INPUT_ROLES",
    "FAILURE_CODES",
    "GENOME_KIND_INPUT",
    "GENOME_KIND_MAG",
    "GENOME_REGISTRY_SCHEMA",
    "IDENTITY_IMPL_VERSION",
    "INPUT_GENOME_SOURCE_SCHEMA",
    "KIND_BY_IDENTITY_TAG",
    "PHASE4_CONTRACT_VERSION",
    "PHASE4_FAILURES_SCHEMA",
    "PHASE4IdentityError",
    "SOURCE_FIELD_TO_ROLE",
    "build_binning_attempt_output_rows",
    "build_genome_registry_row",
    "build_input_genome_source_row",
    "derive_input_genome_identity",
    "derive_mag_genome_identity",
    "expected_slot_token",
    "load_sequence_object_index",
    "normalize_fasta_content",
    "require_canonical_sample",
    "require_sequence_object",
    "require_sha256",
    "require_submission_sample",
    "validate_binning_attempt_output_rows",
    "validate_genome_registry_rows",
    "validate_input_genome_source_rows",
    "validate_phase4_failure_rows",
    "validate_phase4_tables",
]
