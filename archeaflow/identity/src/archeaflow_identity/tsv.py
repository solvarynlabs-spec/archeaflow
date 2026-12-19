"""Deterministic, key-validated canonical TSV artifact writers."""

from __future__ import annotations

import os
import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .cjson import canonical_json
from .errors import IdentityError

NEWLINE_CHARS = ("\t", "\r", "\n")


@dataclass(frozen=True)
class TSVSchema:
    filename: str
    header: tuple[str, ...]
    unique_keys: tuple[tuple[str, ...], ...]


CANONICAL_SAMPLE_IDENTITY_SCHEMA = TSVSchema(
    filename="canonical_sample_identity.tsv",
    header=(
        "sample_id",
        "namespace",
        "scope",
        "key",
        "identity_implementation_version",
        "creation_metadata",
    ),
    unique_keys=(("sample_id",), ("namespace", "scope", "key")),
)
SAMPLE_ALIAS_SCHEMA = TSVSchema(
    filename="sample_alias.tsv",
    header=(
        "alias_scope",
        "normalized_label",
        "raw_label",
        "sample_id",
        "source",
        "first_submission_id",
    ),
    unique_keys=(("alias_scope", "normalized_label"),),
)
SUBMISSION_SCHEMA = TSVSchema(
    filename="submission.tsv",
    header=(
        "submission_id",
        "creation_metadata",
        "submission_schema_version",
        "identity_implementation_version",
    ),
    unique_keys=(("submission_id",),),
)
SUBMISSION_SAMPLE_SCHEMA = TSVSchema(
    filename="submission_sample.tsv",
    header=(
        "submission_id",
        "sample_id",
        "sample_role",
        "request_digest",
        "params_digest",
    ),
    unique_keys=(("submission_id", "sample_id"),),
)
SAMPLE_RUN_ACCESSION_SCHEMA = TSVSchema(
    filename="sample_run_accession.tsv",
    header=(
        "sample_id",
        "run_accession",
        "source",
        "first_submission_id",
    ),
    unique_keys=(("sample_id", "run_accession"),),
)

SCHEMA_BY_FILENAME = {
    schema.filename: schema
    for schema in (
        CANONICAL_SAMPLE_IDENTITY_SCHEMA,
        SAMPLE_ALIAS_SCHEMA,
        SUBMISSION_SCHEMA,
        SUBMISSION_SAMPLE_SCHEMA,
        SAMPLE_RUN_ACCESSION_SCHEMA,
    )
}


def _cell(value: Any, column: str) -> str:
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        text = canonical_json(value).decode("utf-8")
    elif isinstance(value, bool):
        text = "true" if value else "false"
    elif isinstance(value, (str, int, float)):
        text = str(value)
    else:
        raise IdentityError(f"TSV column {column!r} has unsupported value type")
    for char in NEWLINE_CHARS:
        if char in text:
            raise IdentityError(f"TSV column {column!r} must not contain tabs or newlines")
    return text


def _key_tuple(row: Mapping[str, str], fields: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(row[field] for field in fields)


def validate_tsv_rows(
    schema: TSVSchema, rows: Sequence[Mapping[str, Any]]
) -> list[dict[str, str]]:
    """Validate, key-check, and deterministically sort rows for one schema."""
    normalized: list[dict[str, str]] = []
    for index, row in enumerate(rows):
        if not isinstance(row, Mapping):
            raise IdentityError(f"{schema.filename} row {index} must be a mapping")
        actual = set(row)
        expected = set(schema.header)
        if actual != expected:
            missing = sorted(expected - actual)
            extra = sorted(actual - expected)
            raise IdentityError(
                f"{schema.filename} row {index} columns mismatch; "
                f"missing={missing!r}, extra={extra!r}"
            )
        normalized.append(
            {column: _cell(row[column], column) for column in schema.header}
        )

    for unique_key in schema.unique_keys:
        seen: dict[tuple[str, ...], int] = {}
        for index, row in enumerate(normalized):
            key = _key_tuple(row, unique_key)
            if key in seen:
                raise IdentityError(
                    f"{schema.filename} duplicate key {dict(zip(unique_key, key))!r} "
                    f"at rows {seen[key]} and {index}"
                )
            seen[key] = index

    primary = schema.unique_keys[0]
    return sorted(normalized, key=lambda row: _key_tuple(row, primary))


def write_tsv_atomic(
    path: str | Path, schema: TSVSchema, rows: Sequence[Mapping[str, Any]]
) -> Path:
    """Publish one canonical TSV with an explicit header and atomic replacement."""
    destination = Path(path)
    if destination.name != schema.filename:
        raise IdentityError(
            f"expected artifact name {schema.filename!r}, got {destination.name!r}"
        )
    prepared = validate_tsv_rows(schema, rows)
    destination.parent.mkdir(parents=True, exist_ok=True)

    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{destination.name}.", suffix=".tmp", dir=str(destination.parent)
    )
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as handle:
            handle.write("\t".join(schema.header) + "\n")
            for row in prepared:
                handle.write("\t".join(row[column] for column in schema.header) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary_name, destination)
    except BaseException:
        try:
            os.unlink(temporary_name)
        except FileNotFoundError:
            pass
        raise
    return destination


def write_canonical_artifacts(
    output_dir: str | Path, artifacts: Mapping[str, Sequence[Mapping[str, Any]]]
) -> list[Path]:
    """Publish all supplied canonical artifacts in deterministic filename order."""
    unknown = sorted(set(artifacts) - set(SCHEMA_BY_FILENAME))
    if unknown:
        raise IdentityError(f"unknown canonical artifact names: {unknown!r}")
    written: list[Path] = []
    for filename in sorted(artifacts):
        written.append(
            write_tsv_atomic(
                Path(output_dir) / filename,
                SCHEMA_BY_FILENAME[filename],
                artifacts[filename],
            )
        )
    return written
