"""Canonical sample identity resolution for Phase 2."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from .cjson import canonical_json
from .errors import AliasCollisionError, IdentityError, MixedSubmissionError, SampleIdentityError
from .identities import sample_id
from .labels import normalize_label
from .validation import require_nonempty_text
from .version import IDENTITY_IMPL_VERSION

BIOSAMPLE_FIELD = "biosample_accession"
PROJECT_FIELDS = ("project_id", "project_sample_key")
RUNSCOPE_FIELD_ALIASES = (
    "sample_scope_token",
    "scope_token",
    "runscope_token",
)
LABEL_FIELD_ALIASES = (
    "submitted_label",
    "sample_label",
    "submitted_sample_label",
    "raw_label",
    "label",
)
RUN_ACCESSION_FIELD_ALIASES = ("run_accessions", "run_accession", "srr_accession")
LEGACY_FIELD_ALIASES = ("legacy_sample_id", "legacy_label")


@dataclass(frozen=True)
class BioSampleValidationPolicy:
    """Local syntactic BioSample accession policy; never a registry lookup."""

    pattern: str
    name: str = "configured-policy"

    def __post_init__(self) -> None:
        require_nonempty_text(self.pattern, "biosample policy pattern")
        try:
            re.compile(self.pattern)
        except re.error as exc:
            raise IdentityError(f"invalid BioSample validation pattern: {exc}") from exc
        require_nonempty_text(self.name, "biosample policy name")


def biosample_policy_from_mapping(value: object) -> BioSampleValidationPolicy | None:
    """Build a policy from configuration without ever inventing a default."""
    if value is None:
        return None
    if isinstance(value, BioSampleValidationPolicy):
        return value
    if not isinstance(value, Mapping):
        raise IdentityError("biosample policy must be a mapping or None")
    pattern = value.get("pattern")
    name = value.get("name", "configured-policy")
    return BioSampleValidationPolicy(
        pattern=require_nonempty_text(pattern, "biosample policy pattern"),
        name=require_nonempty_text(name, "biosample policy name"),
    )


def validate_biosample_accession(
    value: object, policy: BioSampleValidationPolicy | None
) -> str:
    """Syntactically validate a BioSample accession under an explicit policy.

    This is a local format check only.  It does not establish that an accession
    is registered, current, or resolvable at any external provider.
    """
    if policy is None:
        raise IdentityError(
            "BioSample identity requires an explicitly configured local "
            "validation policy; no policy is configured"
        )
    accession = require_nonempty_text(value, "biosample_accession").strip().upper()
    if re.fullmatch(policy.pattern, accession) is None:
        raise IdentityError(
            f"biosample_accession {accession!r} does not satisfy local policy "
            f"{policy.name!r}"
        )
    return accession


def biosample_sample_id(
    accession: object, policy: BioSampleValidationPolicy | None
) -> str:
    """Return H(['sample_v1', 'biosample', 'biosample', normalized_accession])."""
    normalized = validate_biosample_accession(accession, policy)
    return sample_id("biosample", "biosample", normalized)


def project_sample_id(project_id: object, project_sample_key: object) -> str:
    """Return H(['sample_v1', 'project', 'project:'+project_id, key])."""
    normalized_project = normalize_label(project_id, "project_id")
    normalized_key = normalize_label(project_sample_key, "project_sample_key")
    return sample_id("project", f"project:{normalized_project}", normalized_key)


def runscope_sample_id(scope_token: object, submitted_label: object) -> str:
    """Return H(['sample_v1', 'runscope', 'runscope:'+token, label])."""
    normalized_token = normalize_label(scope_token, "sample_scope_token")
    normalized_label = normalize_label(submitted_label, "submitted_label")
    return sample_id("runscope", f"runscope:{normalized_token}", normalized_label)


@dataclass(frozen=True)
class ResolvedSample:
    """One resolved input sample row, canonical or legacy-only."""

    mode: str
    namespace: str | None
    scope: str | None
    key: str | None
    sample_id: str | None
    legacy_sample_id: str | None
    raw_label: str | None
    alias_scope: str
    identity_source: str
    run_accessions: tuple[str, ...]

    @property
    def sample_key(self) -> str:
        value = self.sample_id if self.sample_id is not None else self.legacy_sample_id
        if value is None:
            raise SampleIdentityError("resolved sample has no sample key")
        return value

    def to_dict(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "namespace": self.namespace,
            "scope": self.scope,
            "key": self.key,
            "sample_id": self.sample_id,
            "legacy_sample_id": self.legacy_sample_id,
            "raw_label": self.raw_label,
            "alias_scope": self.alias_scope,
            "identity_source": self.identity_source,
            "run_accessions": list(self.run_accessions),
        }


def _present(row: Mapping[str, Any], field: str) -> bool:
    return field in row and row[field] is not None


def _first_present(row: Mapping[str, Any], fields: tuple[str, ...]) -> Any:
    for field in fields:
        if _present(row, field):
            return row[field]
    return None


def _run_accessions(row: Mapping[str, Any]) -> tuple[str, ...]:
    values: list[str] = []
    raw = _first_present(row, RUN_ACCESSION_FIELD_ALIASES)
    if raw is None:
        return ()
    candidates = raw if isinstance(raw, (list, tuple)) else [raw]
    for candidate in candidates:
        accession = require_nonempty_text(candidate, "run_accession").strip()
        if accession not in values:
            values.append(accession)
    return tuple(values)


def resolve_sample_identity(
    row: Mapping[str, Any],
    biosample_policy: BioSampleValidationPolicy | None = None,
) -> ResolvedSample:
    """Resolve one sample row under the required namespace precedence.

    Canonical sources are BioSample, project, then runscope.  Legacy-only rows
    preserve their existing label and never receive a fabricated canonical ID.
    """
    if not isinstance(row, Mapping):
        raise SampleIdentityError("sample row must be a mapping")

    has_biosample = _present(row, BIOSAMPLE_FIELD)
    has_project = any(_present(row, field) for field in PROJECT_FIELDS)
    token_field = _first_present_field(row, RUNSCOPE_FIELD_ALIASES)
    has_runscope = token_field is not None
    has_label = any(_present(row, field) for field in LABEL_FIELD_ALIASES)
    has_legacy = any(_present(row, field) for field in LEGACY_FIELD_ALIASES)

    canonical_sources = [
        name
        for name, present in (
            ("biosample", has_biosample),
            ("project", has_project),
            ("runscope", has_runscope),
        )
        if present
    ]

    if len(canonical_sources) > 1:
        raise SampleIdentityError(
            "multiple canonical identity sources supplied "
            f"({', '.join(canonical_sources)}); provide exactly one"
        )
    if canonical_sources and has_legacy:
        raise SampleIdentityError(
            "legacy_sample_id must not be combined with canonical identity fields"
        )

    accessions = _run_accessions(row)
    alias_scope = normalize_label(
        row.get("alias_scope") or (canonical_sources[0] if canonical_sources else "legacy"),
        "alias_scope",
    )
    identity_source = normalize_label(
        row.get("identity_source")
        or (canonical_sources[0] if canonical_sources else "legacy"),
        "identity_source",
    )
    raw_label_value = _first_present(row, LABEL_FIELD_ALIASES)

    if canonical_sources == ["biosample"]:
        normalized = validate_biosample_accession(row[BIOSAMPLE_FIELD], biosample_policy)
        raw_label = (
            require_nonempty_text(raw_label_value, "submitted_label")
            if raw_label_value is not None
            else normalized
        )
        return ResolvedSample(
            mode="canonical",
            namespace="biosample",
            scope="biosample",
            key=normalized,
            sample_id=sample_id("biosample", "biosample", normalized),
            legacy_sample_id=None,
            raw_label=raw_label,
            alias_scope=alias_scope,
            identity_source=identity_source,
            run_accessions=accessions,
        )

    if canonical_sources == ["project"]:
        missing = [field for field in PROJECT_FIELDS if not _present(row, field)]
        if missing:
            raise SampleIdentityError(
                "project identity requires both project_id and project_sample_key; "
                f"missing: {', '.join(missing)}"
            )
        normalized_project = normalize_label(row["project_id"], "project_id")
        normalized_key = normalize_label(row["project_sample_key"], "project_sample_key")
        raw_label = (
            require_nonempty_text(raw_label_value, "submitted_label")
            if raw_label_value is not None
            else normalized_key
        )
        return ResolvedSample(
            mode="canonical",
            namespace="project",
            scope=f"project:{normalized_project}",
            key=normalized_key,
            sample_id=project_sample_id(normalized_project, normalized_key),
            legacy_sample_id=None,
            raw_label=raw_label,
            alias_scope=alias_scope,
            identity_source=identity_source,
            run_accessions=accessions,
        )

    if canonical_sources == ["runscope"]:
        if token_field is None:
            raise SampleIdentityError(
                "runscope identity requires a caller-declared sample_scope_token; "
                "it must be persisted across resume and never inferred"
            )
        if raw_label_value is None:
            raise SampleIdentityError(
                "runscope identity requires submitted_label in addition to "
                "sample_scope_token"
            )
        token = require_nonempty_text(row[token_field], "sample_scope_token")
        normalized_label = normalize_label(raw_label_value, "submitted_label")
        return ResolvedSample(
            mode="canonical",
            namespace="runscope",
            scope=f"runscope:{token}",
            key=normalized_label,
            sample_id=runscope_sample_id(token, normalized_label),
            legacy_sample_id=None,
            raw_label=require_nonempty_text(raw_label_value, "submitted_label"),
            alias_scope=alias_scope,
            identity_source=identity_source,
            run_accessions=accessions,
        )

    if not canonical_sources and has_label and not has_legacy:
        raise SampleIdentityError(
            "runscope identity requires a caller-declared sample_scope_token; "
            "a submitted label alone is not an identity"
        )

    legacy_value = _first_present(row, LEGACY_FIELD_ALIASES)
    if legacy_value is not None:
        legacy = require_nonempty_text(legacy_value, "legacy_sample_id")
        return ResolvedSample(
            mode="legacy",
            namespace=None,
            scope=None,
            key=None,
            sample_id=None,
            legacy_sample_id=legacy,
            raw_label=require_nonempty_text(raw_label_value, "raw_label")
            if raw_label_value is not None
            else legacy,
            alias_scope=alias_scope,
            identity_source=identity_source,
            run_accessions=accessions,
        )

    raise SampleIdentityError(
        "sample row has no resolvable identity; provide exactly one canonical "
        "namespace or a legacy_sample_id"
    )


def _first_present_field(row: Mapping[str, Any], fields: tuple[str, ...]) -> str | None:
    for field in fields:
        if _present(row, field):
            return field
    return None


def resolve_submission_samples(
    rows: list[Mapping[str, Any]] | tuple[Mapping[str, Any], ...],
    biosample_policy: BioSampleValidationPolicy | None = None,
) -> tuple[ResolvedSample, ...]:
    """Resolve all rows and reject mixed canonical/legacy submissions."""
    resolved = tuple(resolve_sample_identity(row, biosample_policy) for row in rows)
    modes = {item.mode for item in resolved}
    if len(modes) > 1:
        raise MixedSubmissionError(
            "a submission must be consistently canonical or legacy-only; "
            f"found modes: {', '.join(sorted(modes))}"
        )
    return resolved


def build_canonical_sample_identity_rows(
    resolved: tuple[ResolvedSample, ...],
    submission_id: str,
    created_by: str = "archeaflow",
) -> list[dict[str, str]]:
    """Build canonical_sample_identity rows; legacy rows are intentionally omitted."""
    creation_metadata = canonical_json(
        {
            "submission_id": submission_id,
            "created_by": normalize_label(created_by, "created_by"),
        }
    ).decode("utf-8")
    rows: dict[str, dict[str, str]] = {}
    tuples: dict[tuple[str, str, str], str] = {}
    for item in resolved:
        if item.mode != "canonical" or item.sample_id is None:
            continue
        assert item.namespace is not None
        assert item.scope is not None
        assert item.key is not None
        tuple_key = (item.namespace, item.scope, item.key)
        if tuple_key in tuples and tuples[tuple_key] != item.sample_id:
            raise SampleIdentityError(
                "namespace/scope/key tuple maps to multiple sample IDs: "
                f"{tuple_key!r}"
            )
        tuples[tuple_key] = item.sample_id
        rows.setdefault(
            item.sample_id,
            {
                "sample_id": item.sample_id,
                "namespace": item.namespace,
                "scope": item.scope,
                "key": item.key,
                "identity_implementation_version": IDENTITY_IMPL_VERSION,
                "creation_metadata": creation_metadata,
            },
        )
    return [rows[key] for key in sorted(rows)]


def build_sample_aliases(
    resolved: tuple[ResolvedSample, ...], submission_id: str
) -> list[dict[str, str]]:
    """Build alias rows; an alias key may not map to two canonical samples."""
    from .validation import require_nonempty_text as require_text

    rows: dict[tuple[str, str], dict[str, str]] = {}
    owners: dict[tuple[str, str], str] = {}
    for item in resolved:
        if item.mode != "canonical" or item.sample_id is None:
            continue
        normalized = normalize_label(item.raw_label or item.key, "normalized_label")
        raw_label = require_text(item.raw_label or item.key, "raw_label")
        for char in "\t\r\n":
            if char in raw_label:
                raise IdentityError("raw_label must not contain tabs or newlines")
        key = (item.alias_scope, normalized)
        owner = owners.get(key)
        if owner is not None and owner != item.sample_id:
            raise AliasCollisionError(
                f"alias ({item.alias_scope!r}, {normalized!r}) already maps to "
                f"sample {owner}; cannot also map to {item.sample_id}"
            )
        owners[key] = item.sample_id
        rows[key] = {
            "alias_scope": item.alias_scope,
            "normalized_label": normalized,
            "raw_label": raw_label,
            "sample_id": item.sample_id,
            "source": item.identity_source,
            "first_submission_id": submission_id,
        }
    return [rows[key] for key in sorted(rows)]


def build_sample_run_accessions(
    resolved: tuple[ResolvedSample, ...], submission_id: str
) -> list[dict[str, str]]:
    """Collect sequencing-run accessions without affecting biological identity."""
    rows: dict[tuple[str, str], dict[str, str]] = {}
    for item in resolved:
        if item.mode != "canonical" or item.sample_id is None:
            continue
        for accession in item.run_accessions:
            key = (item.sample_id, accession)
            rows.setdefault(
                key,
                {
                    "sample_id": item.sample_id,
                    "run_accession": accession,
                    "source": item.identity_source,
                    "first_submission_id": submission_id,
                },
            )
    return [rows[key] for key in sorted(rows)]
