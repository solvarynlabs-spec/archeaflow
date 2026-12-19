"""Submission identity, fingerprinting, and resume validation."""

from __future__ import annotations

import uuid
from collections.abc import Callable, Mapping
from typing import Any

from .cjson import canonical_json
from .digests import H, require_sha256_hex
from .errors import IdentityError, SubmissionResumeError
from .labels import normalize_label
from .validation import require_nonempty_text
from .version import IDENTITY_IMPL_VERSION

SUBMISSION_SCHEMA_VERSION = "submission_v1"
SUBMISSION_REQUEST_SET_TAG = "submission_request_set_v1"


def new_submission_id(uuid_factory: Callable[[], uuid.UUID] | None = None) -> str:
    """Generate one independent UUIDv4 submission identifier."""
    factory = uuid_factory or uuid.uuid4
    value = factory()
    if not isinstance(value, uuid.UUID) or value.version != 4:
        raise IdentityError("submission_id factory must return a UUIDv4")
    return str(value)


def is_submission_id(value: object) -> bool:
    """Return True only for a canonical lowercase UUIDv4 string."""
    if not isinstance(value, str):
        return False
    try:
        parsed = uuid.UUID(value)
    except (ValueError, AttributeError):
        return False
    return parsed.version == 4 and str(parsed) == value


def require_submission_id(value: object, name: str = "submission_id") -> str:
    if not is_submission_id(value):
        raise IdentityError(f"{name} must be a lowercase UUIDv4")
    return value


def _request_entries(sample_requests: Any) -> list[list[str]]:
    if not isinstance(sample_requests, (list, tuple)):
        raise IdentityError("sample_requests must be a list")
    entries: list[list[str]] = []
    for index, entry in enumerate(sample_requests):
        if isinstance(entry, Mapping):
            sample_key = entry.get("sample_key", entry.get("sample_id"))
            digest = entry.get("request_digest")
        elif isinstance(entry, (list, tuple)) and len(entry) == 2:
            sample_key, digest = entry
        else:
            raise IdentityError(
                f"sample_requests[{index}] must be a mapping or a two-item sequence"
            )
        entries.append(
            [
                require_nonempty_text(sample_key, f"sample_requests[{index}] sample key"),
                require_sha256_hex(digest, f"sample_requests[{index}] request_digest"),
            ]
        )
    return sorted(entries)


def submission_request_fingerprint(sample_requests: Any) -> str:
    """Batch fingerprint of one request set; never a per-sample request digest.

    The batch is reduced to the sorted ``[sample_key, request_digest]`` pairs
    produced by :func:`_request_entries`. Non-identity metadata (roles, paths,
    input layouts, provenance) is deliberately excluded. The same function is
    used for a whole submission and for one adapter-request batch; callers name
    the scope in the field they publish.
    """
    return H([SUBMISSION_REQUEST_SET_TAG, _request_entries(sample_requests)])


def build_submission_row(
    submission_id: str,
    submission_request_fingerprint_value: str,
    created_by: str = "archeaflow",
) -> dict[str, str]:
    submission_id = require_submission_id(submission_id)
    fingerprint = require_sha256_hex(
        submission_request_fingerprint_value, "submission_request_fingerprint"
    )
    creation_metadata = canonical_json(
        {
            "created_by": normalize_label(created_by, "created_by"),
            "submission_request_fingerprint": fingerprint,
        }
    ).decode("utf-8")
    return {
        "submission_id": submission_id,
        "creation_metadata": creation_metadata,
        "submission_schema_version": SUBMISSION_SCHEMA_VERSION,
        "identity_implementation_version": IDENTITY_IMPL_VERSION,
    }


def build_submission_envelope(
    submission_id: str,
    sample_requests: Any,
    created_by: str = "archeaflow",
) -> dict[str, Any]:
    """Build the persisted parent execution envelope for one submission."""
    fingerprint = submission_request_fingerprint(sample_requests)
    row = build_submission_row(submission_id, fingerprint, created_by)
    return {
        "submission_id": row["submission_id"],
        "submission_schema_version": row["submission_schema_version"],
        "identity_implementation_version": row["identity_implementation_version"],
        "creation_metadata": row["creation_metadata"],
        "submission_request_fingerprint": fingerprint,
    }


def build_submission_sample_rows(
    submission_id: str, sample_requests: Any
) -> list[dict[str, str]]:
    """Build submission_sample rows with PRIMARY KEY (submission_id, sample_id).

    Identical repeats of the same logical row collapse to one row. Any different
    row for the same submission/sample pair — including a different
    ``request_digest``, ``params_digest``, or ``sample_role`` — is rejected: one
    sample appears at most once in a submission, and changed request content
    requires a new independent submission.
    """
    submission_id = require_submission_id(submission_id)
    rows: dict[str, dict[str, str]] = {}
    for index, entry in enumerate(sample_requests):
        if not isinstance(entry, Mapping):
            raise IdentityError(f"sample_requests[{index}] must be a mapping")
        sample_key = entry.get("sample_key", entry.get("sample_id"))
        sample_key = require_nonempty_text(sample_key, f"sample_requests[{index}] sample key")
        digest = require_sha256_hex(
            entry.get("request_digest"), f"sample_requests[{index}] request_digest"
        )
        row = {
            "submission_id": submission_id,
            "sample_id": sample_key,
            "sample_role": normalize_label(
                entry.get("sample_role", "sample"), f"sample_requests[{index}] sample_role"
            ),
            "request_digest": digest,
            "params_digest": require_sha256_hex(
                entry.get("params_digest"), f"sample_requests[{index}] params_digest"
            ),
        }
        if sample_key in rows:
            existing = rows[sample_key]
            if existing == row:
                continue
            changed = sorted(name for name in row if existing.get(name) != row[name])
            raise IdentityError(
                "submission_sample PRIMARY KEY (submission_id, sample_id) conflict "
                f"for sample {sample_key!r}: differing fields {changed!r}. A changed "
                "request requires a new submission."
            )
        rows[sample_key] = row
    return [rows[key] for key in sorted(rows)]


def validate_resume_envelope(
    envelope: Mapping[str, Any], sample_requests: Any
) -> str:
    """Validate a resumed envelope and return its reused submission UUID.

    A changed logical request produces a different request fingerprint and is
    rejected here; callers must create a new independent submission.
    """
    if not isinstance(envelope, Mapping):
        raise SubmissionResumeError("submission envelope must be a mapping")

    submission_id = require_submission_id(envelope.get("submission_id"))
    expected = submission_request_fingerprint(sample_requests)

    checks = (
        (
            "submission_schema_version",
            envelope.get("submission_schema_version"),
            SUBMISSION_SCHEMA_VERSION,
        ),
        (
            "identity_implementation_version",
            envelope.get("identity_implementation_version"),
            IDENTITY_IMPL_VERSION,
        ),
        (
            "submission_request_fingerprint",
            envelope.get("submission_request_fingerprint"),
            expected,
        ),
    )
    for name, actual, wanted in checks:
        if actual != wanted:
            raise SubmissionResumeError(
                f"resumed submission {submission_id} has {name}={actual!r}; "
                f"expected {wanted!r}. Create a new submission when the logical "
                "request changes."
            )
    return submission_id
