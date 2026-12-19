#!/usr/bin/env python3
"""Parent-owned Phase 3 assembly/binning identity helpers.

This module deliberately does not change the installed ``archeaflow_identity``
public API.  It composes the already-approved primitives (AF-CJSON-1,
AF-FASTA-1, SHA-256, canonical TSV writer) into the Phase 3 assembly and
binning identity contract.

All persistent state lives below ``$ARCHEAFLOW_IDENTITY_ROOT``.  Object paths,
temporary paths, and session metadata never enter an identity digest.
"""

from __future__ import annotations

import csv
import fcntl
import json
import os
import re
import tempfile
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import archeaflow_identity as af
from archeaflow_identity.tsv import validate_tsv_rows

PHASE3_CONTRACT_VERSION = "phase3_identity_v1"

AF_FASTA_VERSION = af.AF_FASTA_VERSION
IDENTITY_IMPL_VERSION = af.IDENTITY_IMPL_VERSION

STAGE_ASSEMBLY = "assembly"
STAGE_BINNING = "binning"
STAGE_QC = "qc"
STAGE_TAXONOMY = "taxonomy"
STAGE_NON_IDENTITY = "non_identity"
ALL_STAGES = (
    STAGE_ASSEMBLY,
    STAGE_BINNING,
    STAGE_QC,
    STAGE_TAXONOMY,
    STAGE_NON_IDENTITY,
)

STAGE_PARAMETERS: dict[str, frozenset[str]] = {
    STAGE_ASSEMBLY: frozenset(
        {
            "assembler",
            "assembler_version",
            "coassemble_group",
            "ancient_dna",
            "host_fasta",
            "skip_clipping",
            "skip_adapter_trimming",
            "skip_longread_filtering",
        }
    ),
    STAGE_BINNING: frozenset(
        {
            "binning_tools",
            "binner_versions",
            "binning_map_mode",
            "refine_bins",
            "min_contig_size",
            "skip_binning",
        }
    ),
    STAGE_QC: frozenset(
        {
            "run_qc",
            "skip_shortread_qc",
            "skip_longread_qc",
            "skip_fastqc",
            "skip_binqc",
            "skip_quast",
            "min_contig_size",
            "run_checkm2",
            "checkm2_db",
            "busco_db",
            "busco_db_lineage",
        }
    ),
    STAGE_TAXONOMY: frozenset({"gtdb_db", "skip_gtdbtk"}),
    STAGE_NON_IDENTITY: frozenset({"skip_prodigal", "skip_prokka"}),
}

KNOWN_PARAMETERS = frozenset().union(
    *(STAGE_PARAMETERS[stage] for stage in ALL_STAGES)
)

SKIP_STEP_TO_PARAMETER = {
    "clipping": "skip_clipping",
    "adapter_trimming": "skip_adapter_trimming",
    "longread_filtering": "skip_longread_filtering",
    "shortread_qc": "skip_shortread_qc",
    "longread_qc": "skip_longread_qc",
    "fastqc": "skip_fastqc",
    "binqc": "skip_binqc",
    "quast": "skip_quast",
    "gtdbtk": "skip_gtdbtk",
    "prodigal": "skip_prodigal",
    "prokka": "skip_prokka",
    "binning": "skip_binning",
}

ALLOWED_ASSEMBLERS = frozenset(
    {"megahit", "spades", "spadeshybrid", "flye", "metamdbg"}
)
ALLOWED_BINNERS = frozenset(
    {"metabat2", "maxbin2", "concoct", "semibin2", "comebin", "metabinner"}
)

FORBIDDEN_ADDITIONAL_ARGS = frozenset(
    set(KNOWN_PARAMETERS)
    | {"skip_steps", "additional_args"}
    | {f"skip_{name}" for name in ALLOWED_ASSEMBLERS}
    | {f"skip_{name}" for name in ALLOWED_BINNERS}
    | {f"skip_{step}" for step in SKIP_STEP_TO_PARAMETER}
    | {"input", "assembly_input", "outdir", "single_end", "assembly"}
)

ASSEMBLY_STATUSES = frozenset({"SUCCESS", "FAILED", "SKIPPED"})
BINNING_STATUSES = frozenset({"SUCCESS", "ZERO_BINS", "FAILED", "SKIPPED"})

SEQUENCE_OBJECT_SCHEMA = af.TSVSchema(
    filename="sequence_object.tsv",
    header=(
        "normalization_version",
        "content_digest",
        "object_path",
        "byte_size",
        "identity_impl_version",
        "created_at",
    ),
    unique_keys=(("normalization_version", "content_digest"),),
)
ASSEMBLY_TABLE_SCHEMA = af.TSVSchema(
    filename="assembly_table.tsv",
    header=(
        "assembly_id",
        "sample_id",
        "assembly_config_digest",
        "assembler",
        "assembler_version",
        "pipeline",
        "pipeline_version",
        "assembly_params_digest",
        "assembly_content_digest",
        "normalization_version",
        "identity_impl_version",
        "created_at",
    ),
    unique_keys=(
        ("assembly_id",),
        (
            "sample_id",
            "assembly_config_digest",
            "assembly_content_digest",
            "normalization_version",
        ),
    ),
)
ASSEMBLY_ATTEMPT_SCHEMA = af.TSVSchema(
    filename="assembly_attempt.tsv",
    header=(
        "assembly_attempt_id",
        "submission_id",
        "sample_id",
        "request_digest",
        "attempt_index",
        "assembly_config_digest",
        "assembly_allocation_key",
        "status",
        "assembly_generated",
        "assembly_id",
        "params_digest",
        "assembly_params_digest",
        "failure_code",
        "failure_message",
        "skip_reason",
        "identity_impl_version",
        "created_at",
        "completed_at",
    ),
    unique_keys=(("assembly_attempt_id",),),
)
BINNING_CONTEXT_SCHEMA = af.TSVSchema(
    filename="binning_context.tsv",
    header=(
        "binning_context_id",
        "assembly_id",
        "sample_id",
        "binning_config_digest",
        "pipeline",
        "pipeline_version",
        "binning_params_digest",
        "binner_versions",
        "normalization_version",
        "identity_impl_version",
        "created_at",
    ),
    unique_keys=(
        ("binning_context_id",),
        ("assembly_id", "binning_config_digest", "normalization_version"),
    ),
)
BINNING_ATTEMPT_SCHEMA = af.TSVSchema(
    filename="binning_attempt.tsv",
    header=(
        "binning_attempt_id",
        "submission_id",
        "sample_id",
        "request_digest",
        "attempt_index",
        "binning_allocation_key",
        "binning_context_id",
        "assembly_attempt_id",
        "binning_status",
        "recovered_bin_count",
        "failure_code",
        "failure_message",
        "skip_reason",
        "identity_impl_version",
        "created_at",
        "completed_at",
    ),
    unique_keys=(("binning_attempt_id",),),
)

PHASE3_SCHEMAS = (
    SEQUENCE_OBJECT_SCHEMA,
    ASSEMBLY_TABLE_SCHEMA,
    ASSEMBLY_ATTEMPT_SCHEMA,
    BINNING_CONTEXT_SCHEMA,
    BINNING_ATTEMPT_SCHEMA,
)
SCHEMA_BY_FILENAME = {schema.filename: schema for schema in PHASE3_SCHEMAS}


class Phase3IdentityError(RuntimeError):
    """Raised when Phase 3 identity inputs or persistence are unusable."""


def _require_mapping(value: object, name: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise Phase3IdentityError(f"{name} must be a mapping")
    return value


def _require_text(value: object, name: str) -> str:
    if isinstance(value, os.PathLike):
        value = os.fspath(value)
    if not isinstance(value, str) or value == "":
        raise Phase3IdentityError(f"{name} must be a non-empty string")
    if any(char in value for char in "\t\r\n"):
        raise Phase3IdentityError(f"{name} must not contain tabs or newlines")
    return value


def _require_sha256(value: object, name: str) -> str:
    text = _require_text(value, name)
    if not af.is_sha256_hex(text):
        raise Phase3IdentityError(f"{name} must be lowercase 64-character SHA-256 hex")
    return text


def _require_submission_id(value: object, name: str = "submission_id") -> str:
    """Submission IDs remain the UUIDv4 values minted by Phase 2."""
    text = _require_text(value, name)
    if not af.is_submission_id(text):
        raise Phase3IdentityError(f"{name} must be the canonical UUIDv4 submission ID")
    return text


def _normalize_tool_name(value: object, allowed: frozenset[str], name: str) -> str:
    text = _require_text(value, name)
    normalized = text.strip().lower()
    if normalized not in allowed:
        raise Phase3IdentityError(
            f"{name} {text!r} is not an approved nf-core/mag 5.5.0 tool name"
        )
    return normalized


def _require_version(value: object, name: str) -> str:
    text = _require_text(value, name)
    if text.strip().lower() in {"unknown", "unspecified", "n/a", "na", "none", "null"}:
        raise Phase3IdentityError(f"{name} must come from executed-tool evidence")
    return text


def _normalize_arg_name(value: object) -> str:
    text = _require_text(value, "additional_args key")
    return text.lstrip("-").replace("-", "_")


def _canonical_copy(value: object) -> object:
    try:
        return json.loads(af.canonical_json(value).decode("utf-8"))
    except Exception as exc:
        raise Phase3IdentityError(f"parameter value is not AF-CJSON-1 compatible: {exc}") from exc


def _normalize_stage_assignments(value: object) -> dict[str, tuple[str, ...]]:
    if value is None:
        return {}
    raw = _require_mapping(value, "additional_args_stages")
    normalized: dict[str, tuple[str, ...]] = {}
    for key, stages in raw.items():
        name = _normalize_arg_name(key)
        if isinstance(stages, str):
            stage_list = [stages]
        elif isinstance(stages, Sequence) and not isinstance(stages, (str, bytes)):
            stage_list = list(stages)
        else:
            raise Phase3IdentityError(
                f"additional_args_stages[{key!r}] must be a stage or list of stages"
            )
        if not stage_list:
            raise Phase3IdentityError(
                f"additional_args_stages[{key!r}] must name at least one stage"
            )
        checked: list[str] = []
        for stage in stage_list:
            stage_text = _require_text(stage, f"additional_args_stages[{key!r}] stage")
            if stage_text not in ALL_STAGES:
                raise Phase3IdentityError(
                    f"unknown stage {stage_text!r} for additional_args key {key!r}"
                )
            if stage_text == STAGE_NON_IDENTITY:
                raise Phase3IdentityError(
                    f"additional_args key {key!r} cannot be assigned to a non-identity stage"
                )
            checked.append(stage_text)
        normalized[name] = tuple(sorted(set(checked)))
    return normalized


def normalize_resolved_parameters(
    parameters: object, additional_args_stages: object = None
) -> dict[str, Any]:
    """Validate and canonicalize one resolved parameter object.

    ``skip_steps`` is expanded into the explicit stage-class booleans.  Every
    additional arg must be explicitly assigned to at least one identity stage;
    otherwise it cannot affect a digest.
    """
    raw = _require_mapping(parameters, "resolved_parameters")
    value: dict[str, Any] = dict(raw)
    assignments = _normalize_stage_assignments(additional_args_stages)

    skip_steps = value.pop("skip_steps", ())
    if skip_steps is None:
        skip_steps = ()
    if not isinstance(skip_steps, (list, tuple)):
        raise Phase3IdentityError("skip_steps must be a list or tuple")
    for step in skip_steps:
        step_text = _require_text(step, "skip_steps entry")
        if step_text not in SKIP_STEP_TO_PARAMETER:
            raise Phase3IdentityError(f"unknown skip_step {step_text!r}")
        target = SKIP_STEP_TO_PARAMETER[step_text]
        if target in value and value[target] is not True:
            raise Phase3IdentityError(
                f"skip_steps entry {step_text!r} conflicts with explicit {target!r}"
            )
        value[target] = True

    unknown = sorted(set(value) - KNOWN_PARAMETERS - {"additional_args"})
    if unknown:
        raise Phase3IdentityError(f"unknown resolved parameters: {unknown!r}")

    binners = value.get("binning_tools")
    if binners is not None:
        if not isinstance(binners, (list, tuple)) or not binners:
            raise Phase3IdentityError("binning_tools must be a non-empty list or tuple")
        normalized_binners = [
            _normalize_tool_name(item, ALLOWED_BINNERS, "binning_tools entry")
            for item in binners
        ]
        if len(set(normalized_binners)) != len(normalized_binners):
            raise Phase3IdentityError("binning_tools contains a duplicate binner")
        value["binning_tools"] = sorted(normalized_binners)

    if "assembler" in value:
        value["assembler"] = _normalize_tool_name(
            value["assembler"], ALLOWED_ASSEMBLERS, "assembler"
        )
    if "assembler_version" in value:
        value["assembler_version"] = _require_version(
            value["assembler_version"], "assembler_version"
        )
    if "binner_versions" in value:
        value["binner_versions"] = normalize_binner_versions(value["binner_versions"])

    raw_additional = value.pop("additional_args", {})
    if raw_additional is None:
        raw_additional = {}
    raw_additional = _require_mapping(raw_additional, "additional_args")
    normalized_additional: dict[str, Any] = {}
    additional_by_stage: dict[str, dict[str, Any]] = {stage: {} for stage in ALL_STAGES}
    for key, item in raw_additional.items():
        name = _normalize_arg_name(key)
        if name in FORBIDDEN_ADDITIONAL_ARGS:
            raise Phase3IdentityError(
                f"additional_args key {key!r} is controlled by the adapter or executor"
            )
        if name not in assignments:
            raise Phase3IdentityError(
                f"additional_args key {key!r} has no explicit stage assignment"
            )
        normalized_additional[name] = _canonical_copy(item)
        for stage in assignments[name]:
            additional_by_stage[stage][name] = _canonical_copy(item)
    if normalized_additional:
        value["additional_args"] = normalized_additional
    value["additional_args_by_stage"] = additional_by_stage
    return value


def normalize_binner_versions(value: object) -> list[list[str]]:
    """Return sorted ``[[binner, version], ...]`` from executed-tool evidence."""
    if not isinstance(value, Sequence) or isinstance(value, (str, bytes)):
        raise Phase3IdentityError("binner_versions must be a list of pairs")
    pairs: list[list[str]] = []
    seen: set[str] = set()
    for item in value:
        if not isinstance(item, Sequence) or isinstance(item, (str, bytes)) or len(item) != 2:
            raise Phase3IdentityError("each binner_versions entry must be [name, version]")
        name = _normalize_tool_name(item[0], ALLOWED_BINNERS, "binner_versions name")
        version = _require_version(item[1], f"binner_versions[{name}] version")
        if name in seen:
            raise Phase3IdentityError(f"duplicate binner_versions name: {name!r}")
        seen.add(name)
        pairs.append([name, version])
    return sorted(pairs, key=lambda pair: (pair[0], pair[1]))


def _stage_parameters(normalized: Mapping[str, Any], stage: str) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key in sorted(STAGE_PARAMETERS[stage]):
        if key in normalized:
            result[key] = _canonical_copy(normalized[key])
    assigned = normalized.get("additional_args_by_stage", {})
    if isinstance(assigned, Mapping) and assigned.get(stage):
        result["additional_args"] = _canonical_copy(assigned[stage])
    return result


def _stage_digest(tag: str, parameters: object, stage: str, assignments: object) -> str:
    normalized = normalize_resolved_parameters(parameters, assignments)
    return af.H([tag, _stage_parameters(normalized, stage)])


def assembly_params_digest(parameters: object, additional_args_stages: object = None) -> str:
    return _stage_digest("params_assembly_v1", parameters, STAGE_ASSEMBLY, additional_args_stages)


def binning_params_digest(parameters: object, additional_args_stages: object = None) -> str:
    return _stage_digest("params_binning_v1", parameters, STAGE_BINNING, additional_args_stages)


def qc_params_digest(parameters: object, additional_args_stages: object = None) -> str:
    return _stage_digest("params_qc_v1", parameters, STAGE_QC, additional_args_stages)


def taxonomy_params_digest(parameters: object, additional_args_stages: object = None) -> str:
    return _stage_digest("params_taxonomy_v1", parameters, STAGE_TAXONOMY, additional_args_stages)


def assembly_config_digest(
    pipeline: object, pipeline_version: object, params_digest_value: object
) -> str:
    return af.H(
        [
            "assembly_config_v1",
            {
                "pipeline": _require_text(pipeline, "pipeline"),
                "pipeline_version": _require_text(pipeline_version, "pipeline_version"),
                "assembly_params_digest": _require_sha256(
                    params_digest_value, "assembly_params_digest"
                ),
                "normalization": AF_FASTA_VERSION,
            },
        ]
    )


def assembly_id(
    sample_id_value: object, config_digest: object, content_digest: object
) -> str:
    return af.H(
        [
            "assembly_v1",
            AF_FASTA_VERSION,
            _require_text(sample_id_value, "sample_id"),
            _require_sha256(config_digest, "assembly_config_digest"),
            _require_sha256(content_digest, "assembly_content_digest"),
        ]
    )


def binning_config_digest(
    pipeline: object,
    pipeline_version: object,
    params_digest_value: object,
    versions: object,
) -> str:
    return af.H(
        [
            "binning_config_v1",
            {
                "pipeline": _require_text(pipeline, "pipeline"),
                "pipeline_version": _require_text(pipeline_version, "pipeline_version"),
                "binning_params_digest": _require_sha256(
                    params_digest_value, "binning_params_digest"
                ),
                "binner_versions": normalize_binner_versions(versions),
                "normalization": AF_FASTA_VERSION,
            },
        ]
    )


def binning_context_id(assembly_id_value: object, config_digest: object) -> str:
    return af.H(
        [
            "binning_context_v1",
            _require_sha256(assembly_id_value, "assembly_id"),
            _require_sha256(config_digest, "binning_config_digest"),
        ]
    )


def assembly_attempt_id(
    submission_id_value: object,
    request_digest: object,
    attempt_index: object,
    sample_id_value: object,
    config_digest: object,
) -> str:
    return af.H(
        [
            "assembly_attempt_v1",
            _require_submission_id(submission_id_value, "submission_id"),
            _require_sha256(request_digest, "request_digest"),
            _require_nonnegative_int(attempt_index, "attempt_index"),
            _require_text(sample_id_value, "sample_id"),
            _require_sha256(config_digest, "assembly_config_digest"),
        ]
    )


def assembly_allocation_key(
    submission_id_value: object, sample_id_value: object, config_digest: object
) -> str:
    return af.H(
        [
            "alloc_assembly_v1",
            _require_submission_id(submission_id_value, "submission_id"),
            _require_text(sample_id_value, "sample_id"),
            _require_sha256(config_digest, "assembly_config_digest"),
        ]
    )


def binning_attempt_id(
    submission_id_value: object,
    request_digest: object,
    attempt_index: object,
    context_id: object,
) -> str:
    return af.H(
        [
            "binning_attempt_v1",
            _require_submission_id(submission_id_value, "submission_id"),
            _require_sha256(request_digest, "request_digest"),
            _require_nonnegative_int(attempt_index, "attempt_index"),
            _require_sha256(context_id, "binning_context_id"),
        ]
    )


def binning_allocation_key(submission_id_value: object, context_id: object) -> str:
    return af.H(
        [
            "alloc_binning_v1",
            _require_submission_id(submission_id_value, "submission_id"),
            _require_sha256(context_id, "binning_context_id"),
        ]
    )


def _require_nonnegative_int(value: object, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise Phase3IdentityError(f"{name} must be a positive integer")
    return value


def canonicalize_path(value: object, name: str, base_dir: object | None = None) -> Path:
    """Resolve a path to one filesystem identity without requiring it to exist.

    Relative paths are interpreted against ``base_dir`` when supplied (the
    Nextflow launch directory in production), otherwise against the process
    working directory. ``realpath`` normalises ``.``/``..`` and follows
    symlinks in every existing ancestor while leaving missing leaves intact.
    """
    candidate = Path(_require_text(value, name)).expanduser()
    if not candidate.is_absolute():
        base = Path.cwd()
        if base_dir is not None:
            base = Path(_require_text(base_dir, "base_dir")).expanduser()
            if not base.is_absolute():
                base = Path.cwd() / base
            base = Path(os.path.realpath(base))
        candidate = base / candidate
    return Path(os.path.realpath(candidate))


def _same_filesystem_location(left: Path, right: Path) -> bool:
    if left == right:
        return True
    try:
        return left.exists() and right.exists() and os.path.samefile(left, right)
    except OSError:
        return False


def _overlap_detail(identity_root: Path, other: Path, other_label: str) -> str | None:
    if _same_filesystem_location(identity_root, other):
        return (
            f"identity root '{identity_root}' is the same directory as "
            f"{other_label} '{other}'"
        )
    for ancestor in identity_root.parents:
        if _same_filesystem_location(ancestor, other):
            return (
                f"identity root '{identity_root}' is inside {other_label} '{other}'"
            )
    for ancestor in other.parents:
        if _same_filesystem_location(ancestor, identity_root):
            return (
                f"{other_label} '{other}' is inside identity root '{identity_root}'"
            )
    return None


def require_identity_root(root: object, base_dir: object | None = None) -> Path:
    """Fail closed before execution if persistent identity storage is unusable."""
    path = canonicalize_path(root, "identity_root", base_dir)
    if not path.is_dir():
        raise Phase3IdentityError(f"identity root does not exist or is not a directory: {path}")
    if not os.access(path, os.W_OK | os.X_OK):
        raise Phase3IdentityError(f"identity root is not writable: {path}")
    try:
        probe = path / ".phase3-lock-probe"
        descriptor = os.open(probe, os.O_CREAT | os.O_RDWR, 0o600)
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
            fcntl.flock(descriptor, fcntl.LOCK_UN)
        finally:
            os.close(descriptor)
        probe.unlink(missing_ok=True)
    except (ImportError, OSError) as exc:
        raise Phase3IdentityError(f"identity root does not support exclusive locking: {exc}") from exc
    return path


def require_isolated_identity_root(
    root: object,
    work_dir: object,
    outdir: object,
    base_dir: object | None = None,
) -> Path:
    """Authoritative Phase 3 preflight for persistent identity isolation.

    The root must be a separate physical directory tree from both the Nextflow
    work directory and the resolved pipeline output directory. All three paths
    are canonicalised here so callers never compare raw strings.
    """
    identity_root = canonicalize_path(root, "identity_root", base_dir)
    for label, value in (
        ("Nextflow work directory", work_dir),
        ("resolved pipeline output directory", outdir),
    ):
        other = canonicalize_path(value, label, base_dir)
        detail = _overlap_detail(identity_root, other, label)
        if detail is not None:
            raise Phase3IdentityError(
                f"{detail}. The persistent identity root must be outside both "
                "the Nextflow work directory and the resolved pipeline output directory."
            )
    return require_identity_root(identity_root, base_dir)


def _fsync_directory(path: Path) -> None:
    descriptor = os.open(path, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _atomic_write(path: Path, data: bytes) -> None:
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent)
    )
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary_name, path)
        _fsync_directory(path.parent)
    except BaseException:
        try:
            os.unlink(temporary_name)
        except FileNotFoundError:
            pass
        raise


def allocate_attempt_index(root: object, kind: str, allocation_key: object) -> int:
    """Reserve the next never-reused attempt index under an exclusive lock."""
    if kind not in ("assembly", "binning"):
        raise Phase3IdentityError(f"unknown attempt kind: {kind!r}")
    base = require_identity_root(root) / "v1" / "attempts" / kind
    base.mkdir(parents=True, exist_ok=True)
    key = _require_sha256(allocation_key, "allocation_key")
    counter = base / f"{key}.json"
    lock = base / f"{key}.lock"
    descriptor = os.open(lock, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        last = 0
        if counter.is_file():
            try:
                loaded = json.loads(counter.read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise Phase3IdentityError(f"corrupt attempt counter {counter}: {exc}") from exc
            if not isinstance(loaded, Mapping) or loaded.get("version") != 1:
                raise Phase3IdentityError(f"unsupported attempt counter format: {counter}")
            value = loaded.get("last_index")
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise Phase3IdentityError(f"invalid attempt counter value in {counter}")
            last = value
        next_index = last + 1
        payload = {"version": 1, "last_index": next_index}
        _atomic_write(counter, af.canonical_json(payload) + b"\n")
        return next_index
    finally:
        try:
            fcntl.flock(descriptor, fcntl.LOCK_UN)
        finally:
            os.close(descriptor)


def publish_sequence_object(root: object, fasta_bytes: object) -> dict[str, Any]:
    """Publish normalized assembly bytes, reusing a verified existing object."""
    if type(fasta_bytes) is not bytes:
        raise Phase3IdentityError("assembly FASTA input must be bytes")
    base = require_identity_root(root)
    try:
        normalized = af.normalize_fasta(fasta_bytes)
    except Exception as exc:
        raise Phase3IdentityError(f"assembly FASTA is not AF-FASTA-1 valid: {exc}") from exc
    digest = af.H_bytes(normalized)
    object_dir = base / "v1" / "objects" / AF_FASTA_VERSION
    object_dir.mkdir(parents=True, exist_ok=True)
    destination = object_dir / f"{digest}.fasta"

    if destination.is_file():
        existing = destination.read_bytes()
        if existing != normalized or af.H_bytes(existing) != digest:
            raise Phase3IdentityError(
                f"sequence object collision or integrity failure at {destination}"
            )
        return {
            "normalization_version": AF_FASTA_VERSION,
            "content_digest": digest,
            "object_path": f"v1/objects/{AF_FASTA_VERSION}/{digest}.fasta",
            "absolute_path": str(destination),
            "byte_size": len(normalized),
            "reused": True,
        }

    lock = object_dir / f".{digest}.lock"
    descriptor = os.open(lock, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        if destination.is_file():
            existing = destination.read_bytes()
            if existing != normalized or af.H_bytes(existing) != digest:
                raise Phase3IdentityError(
                    f"sequence object collision or integrity failure at {destination}"
                )
            return {
                "normalization_version": AF_FASTA_VERSION,
                "content_digest": digest,
                "object_path": f"v1/objects/{AF_FASTA_VERSION}/{digest}.fasta",
                "absolute_path": str(destination),
                "byte_size": len(normalized),
                "reused": True,
            }
        _atomic_write(destination, normalized)
    finally:
        try:
            fcntl.flock(descriptor, fcntl.LOCK_UN)
        finally:
            os.close(descriptor)
    return {
        "normalization_version": AF_FASTA_VERSION,
        "content_digest": digest,
        "object_path": f"v1/objects/{AF_FASTA_VERSION}/{digest}.fasta",
        "absolute_path": str(destination),
        "byte_size": len(normalized),
        "reused": False,
    }


def read_tsv_rows(path: str | Path, schema: af.TSVSchema) -> list[dict[str, str]]:
    """Read a canonical TSV, verifying its header."""
    source = Path(path)
    if not source.is_file():
        return []
    try:
        with source.open("r", encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle, delimiter="\t")
            if reader.fieldnames != list(schema.header):
                raise Phase3IdentityError(
                    f"{source} header does not match {schema.filename}"
                )
            rows = [dict(row) for row in reader]
    except (OSError, UnicodeDecodeError, csv.Error) as exc:
        raise Phase3IdentityError(f"cannot read TSV {source}: {exc}") from exc
    return rows


def upsert_tsv_rows(
    path: str | Path, schema: af.TSVSchema, rows: Sequence[Mapping[str, Any]]
) -> dict[str, Any]:
    """Append rows while keeping previously published rows immutable."""
    destination = Path(path)
    if destination.name != schema.filename:
        raise Phase3IdentityError(
            f"expected artifact {schema.filename!r}, got {destination.name!r}"
        )
    primary = schema.unique_keys[0]
    destination.parent.mkdir(parents=True, exist_ok=True)
    lock = destination.parent / f".{destination.name}.lock"
    descriptor = os.open(lock, os.O_CREAT | os.O_RDWR, 0o600)
    added = 0
    reused = 0
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        existing = read_tsv_rows(destination, schema)
        by_key: dict[tuple[str, ...], dict[str, str]] = {}
        for row in existing:
            key = tuple(row[field] for field in primary)
            by_key[key] = row
        prepared = validate_tsv_rows(schema, rows)
        for incoming in prepared:
            key = tuple(incoming[field] for field in primary)
            current = by_key.get(key)
            if current is None:
                by_key[key] = incoming
                added += 1
                continue
            if current == incoming:
                reused += 1
                continue
            raise Phase3IdentityError(
                f"immutable {schema.filename} row conflict for {dict(zip(primary, key))!r}"
            )
        merged = [by_key[key] for key in sorted(by_key)]
        validate_tsv_rows(schema, merged)
        _atomic_write(destination, _tsv_bytes(schema, merged))
    finally:
        try:
            fcntl.flock(descriptor, fcntl.LOCK_UN)
        finally:
            os.close(descriptor)
    return {"path": str(destination), "added": added, "reused": reused}


def _tsv_bytes(schema: af.TSVSchema, rows: Sequence[Mapping[str, str]]) -> bytes:
    lines = ["\t".join(schema.header)]
    for row in rows:
        lines.append("\t".join(row[column] for column in schema.header))
    return ("\n".join(lines) + "\n").encode("utf-8")


def _parse_bool(value: object, name: str) -> bool:
    text = _require_text(value, name)
    if text == "true":
        return True
    if text == "false":
        return False
    raise Phase3IdentityError(f"{name} must be 'true' or 'false'")


def _parse_positive_int(
    value: object, name: str, allow_empty: bool = False, allow_zero: bool = False
) -> int | None:
    if allow_empty and (value is None or value == ""):
        return None
    text = _require_text(value, name)
    try:
        parsed = int(text)
    except ValueError as exc:
        raise Phase3IdentityError(f"{name} must be an integer") from exc
    if parsed == 0 and allow_zero:
        return 0
    return _require_nonnegative_int(parsed, name)


def validate_execution_evidence(
    metadata: object,
    parameters: object,
    additional_args_stages: object = None,
    *,
    require_binning: bool = True,
) -> dict[str, Any]:
    """Validate asserted, executed-tool version evidence; never infer versions."""
    data = _require_mapping(metadata, "execution_evidence")
    normalized = normalize_resolved_parameters(parameters, additional_args_stages)
    pipeline = _require_text(data.get("pipeline"), "pipeline")
    pipeline_version = _require_text(data.get("pipeline_version"), "pipeline_version")
    assembler = _normalize_tool_name(
        data.get("assembler"), ALLOWED_ASSEMBLERS, "assembler evidence"
    )
    assembler_version = _require_version(
        data.get("assembler_version"), "assembler_version evidence"
    )
    versions = normalize_binner_versions(data.get("binner_versions"))
    sources = _require_mapping(data.get("version_sources"), "version_sources")
    required_sources = [f"assembler:{assembler}"]
    if require_binning:
        required_sources.extend(f"binner:{name}" for name, _ in versions)
    for key in required_sources:
        source = sources.get(key)
        if not isinstance(source, str) or not source.strip():
            raise Phase3IdentityError(
                f"missing executed-tool version source for {key!r}"
            )
    selected_binners = normalized.get("binning_tools")
    if require_binning and selected_binners:
        evidence_names = sorted(name for name, _ in versions)
        if evidence_names != sorted(selected_binners):
            raise Phase3IdentityError(
                "executed binner versions do not match selected binning_tools: "
                f"evidence={evidence_names!r}, selected={sorted(selected_binners)!r}"
            )
    if not require_binning and versions:
        raise Phase3IdentityError(
            "binner versions were asserted even though binning did not execute"
        )
    if "assembler" in normalized and normalized["assembler"] != assembler:
        raise Phase3IdentityError(
            "executed assembler does not match requested assembler: "
            f"evidence={assembler!r}, requested={normalized['assembler']!r}"
        )
    precomputed = bool(data.get("precomputed_assembly", False))
    precomputed_evidence = None
    if precomputed:
        raw_evidence = _require_mapping(
            data.get("precomputed_assembly_evidence"),
            "precomputed_assembly_evidence",
        )
        evidence_assembler = _normalize_tool_name(
            raw_evidence.get("assembler"), ALLOWED_ASSEMBLERS, "precomputed assembler"
        )
        evidence_version = _require_version(
            raw_evidence.get("assembler_version"), "precomputed assembler_version"
        )
        evidence_source = _require_text(
            raw_evidence.get("source"), "precomputed assembly evidence source"
        )
        if evidence_assembler != assembler or evidence_version != assembler_version:
            raise Phase3IdentityError(
                "precomputed assembly assembler evidence conflicts with run evidence"
            )
        precomputed_evidence = {
            "assembler": evidence_assembler,
            "assembler_version": evidence_version,
            "source": evidence_source,
        }
    return {
        "pipeline": pipeline,
        "pipeline_version": pipeline_version,
        "assembler": assembler,
        "assembler_version": assembler_version,
        "binner_versions": versions,
        "version_sources": dict(sources),
        "precomputed_assembly": precomputed,
        "precomputed_assembly_evidence": precomputed_evidence,
    }


def _read_assembly_fasta(path: object, sample_id_value: str) -> bytes:
    candidate = Path(_require_text(path, "assembly fasta path")).expanduser().resolve()
    if not candidate.is_file():
        raise Phase3IdentityError(
            f"assembly FASTA for sample {sample_id_value!r} is not a file: {candidate}"
        )
    return candidate.read_bytes()


def _empty_row(schema: af.TSVSchema, **fields: object) -> dict[str, str]:
    row = {column: "" for column in schema.header}
    for key, value in fields.items():
        if key not in row:
            raise Phase3IdentityError(f"unknown column {key!r} for {schema.filename}")
        row[key] = "" if value is None else str(value)
    return row


def finalize_phase3(
    *,
    root: object,
    envelope: object,
    summary: object,
    metadata: object,
    output_dir: object,
    additional_args_stages: object = None,
) -> dict[str, Any]:
    """Build, persist, and validate all Phase 3 artifacts for one MAG request."""
    base_root = require_identity_root(root)
    envelope_data = _require_mapping(envelope, "identity envelope")
    summary_data = _require_mapping(summary, "submission summary")
    metadata_data = _require_mapping(metadata, "adapter result metadata")

    if envelope_data.get("identity_envelope_version") != "identity_envelope_v1":
        raise Phase3IdentityError("unsupported identity envelope version")
    submission_id = _require_submission_id(
        envelope_data.get("submission_id") or summary_data.get("submission_id"),
        "submission_id",
    )
    if envelope_data.get("submission_id") != summary_data.get("submission_id"):
        raise Phase3IdentityError("envelope and submission summary disagree")
    samples = envelope_data.get("samples")
    if not isinstance(samples, Sequence) or isinstance(samples, (str, bytes)) or len(samples) != 1:
        raise Phase3IdentityError(
            "Phase 3 v1 supports exactly one biological sample per MAG request; "
            "multi-biological-sample co-assembly is rejected"
        )
    sample = _require_mapping(samples[0], "envelope sample")
    sample_id_value = _require_text(sample.get("sample_id"), "sample_id")
    request_digest = _require_sha256(sample.get("request_digest"), "request_digest")
    params_digest_value = _require_sha256(envelope_data.get("params_digest"), "params_digest")

    request_params = metadata_data.get("parameters")
    if request_params is None:
        request_params = metadata_data.get("resolved_parameters")
    if request_params is None:
        raise Phase3IdentityError("adapter metadata must carry resolved parameters")
    normalized_params = normalize_resolved_parameters(
        request_params, additional_args_stages
    )
    if bool(normalized_params.get("coassemble_group", False)):
        # Single-sample coassembly is allowed but must not widen identity scope.
        if len(samples) != 1:
            raise Phase3IdentityError("multi-sample co-assembly is rejected in v1")

    assembly_status = _require_text(
        metadata_data.get("assembly_status", "SUCCESS"), "assembly_status"
    ).upper()
    if assembly_status not in ASSEMBLY_STATUSES:
        raise Phase3IdentityError(f"unsupported assembly_status: {assembly_status!r}")
    binning_status = _require_text(
        metadata_data.get("binning_status", "SUCCESS"), "binning_status"
    ).upper()
    if binning_status not in BINNING_STATUSES:
        raise Phase3IdentityError(f"unsupported binning_status: {binning_status!r}")

    # FAILED binning still attempted its binners, so its executed version
    # evidence must be retained.  Otherwise the failed attempt would hash a
    # different binning_context_id than its retry, changing the allocation key
    # and losing the strictly increasing attempt index.  Only SKIPPED binning
    # has no binner versions to validate.
    binning_executed = binning_status != "SKIPPED"
    evidence = validate_execution_evidence(
        metadata_data.get("execution_evidence"),
        request_params,
        additional_args_stages,
        require_binning=binning_executed,
    )
    # The adapter reports the version actually stamped by the executed child
    # run.  The accepted assembly_config_v1 formula has no standalone version
    # field, so the executed assembler version must be part of the resolved
    # ASSEMBLY parameters that feed assembly_params_digest.  Never overwrite a
    # caller-supplied version: a disagreement fails closed instead of silently
    # choosing one.
    resolved_params = dict(request_params)
    asserted_assembly_version = _optional_text(
        resolved_params.get("assembler_version"), "assembler_version"
    )
    if asserted_assembly_version is not None and asserted_assembly_version != evidence["assembler_version"]:
        raise Phase3IdentityError(
            "requested assembler_version does not match executed assembler evidence: "
            f"requested={asserted_assembly_version!r}, executed={evidence['assembler_version']!r}"
        )
    resolved_params["assembler_version"] = evidence["assembler_version"]

    a_params_digest = assembly_params_digest(resolved_params, additional_args_stages)
    b_params_digest = binning_params_digest(request_params, additional_args_stages)

    outputs = Path(_require_text(output_dir, "output_dir")).expanduser().resolve()
    outputs.mkdir(parents=True, exist_ok=True)
    created_at = _require_text(
        metadata_data.get("completed_at") or metadata_data.get("created_at") or "",
        "created_at",
    ) if metadata_data.get("completed_at") or metadata_data.get("created_at") else _utc_now()

    a_config = assembly_config_digest(
        evidence["pipeline"], evidence["pipeline_version"], a_params_digest
    )
    a_key = assembly_allocation_key(submission_id, sample_id_value, a_config)
    a_index = allocate_attempt_index(base_root, "assembly", a_key)
    a_attempt_id = assembly_attempt_id(
        submission_id, request_digest, a_index, sample_id_value, a_config
    )

    object_info: dict[str, Any] | None = None
    assembly_row: dict[str, str] | None = None
    assembly_id_value: str | None = None
    failure_code = _optional_text(metadata_data.get("failure_code"), "failure_code")
    failure_message = _optional_text(metadata_data.get("failure_message"), "failure_message")
    skip_reason = _optional_text(metadata_data.get("skip_reason"), "skip_reason")

    if assembly_status == "SUCCESS":
        fasta_path = metadata_data.get("assembly_fasta")
        fasta_bytes = _read_assembly_fasta(fasta_path, sample_id_value)
        object_info = publish_sequence_object(base_root, fasta_bytes)
        assembly_id_value = assembly_id(
            sample_id_value, a_config, object_info["content_digest"]
        )
        assembly_row = _empty_row(
            ASSEMBLY_TABLE_SCHEMA,
            assembly_id=assembly_id_value,
            sample_id=sample_id_value,
            assembly_config_digest=a_config,
            assembler=evidence["assembler"],
            assembler_version=evidence["assembler_version"],
            pipeline=evidence["pipeline"],
            pipeline_version=evidence["pipeline_version"],
            assembly_params_digest=a_params_digest,
            assembly_content_digest=object_info["content_digest"],
            normalization_version=AF_FASTA_VERSION,
            identity_impl_version=IDENTITY_IMPL_VERSION,
            created_at=created_at,
        )
    else:
        if metadata_data.get("assembly_fasta"):
            raise Phase3IdentityError(
                f"{assembly_status} assembly must not publish an assembly artifact"
            )

    assembly_generated = (
        not evidence["precomputed_assembly"] if assembly_status == "SUCCESS" else False
    )
    if assembly_status == "FAILED" and not (failure_code or failure_message):
        raise Phase3IdentityError("FAILED assembly requires failure details")
    if assembly_status == "SKIPPED" and not skip_reason:
        raise Phase3IdentityError("SKIPPED assembly requires an explicit reason")

    a_attempt_row = _empty_row(
        ASSEMBLY_ATTEMPT_SCHEMA,
        assembly_attempt_id=a_attempt_id,
        submission_id=submission_id,
        sample_id=sample_id_value,
        request_digest=request_digest,
        attempt_index=a_index,
        assembly_config_digest=a_config,
        assembly_allocation_key=a_key,
        status=assembly_status,
        assembly_generated=_bool_text(assembly_generated),
        assembly_id=assembly_id_value or "",
        params_digest=params_digest_value,
        assembly_params_digest=a_params_digest,
        failure_code=failure_code or "",
        failure_message=failure_message or "",
        skip_reason=skip_reason or "",
        identity_impl_version=IDENTITY_IMPL_VERSION,
        created_at=created_at,
        completed_at=created_at,
    )

    b_config = binning_config_digest(
        evidence["pipeline"],
        evidence["pipeline_version"],
        b_params_digest,
        evidence["binner_versions"],
    )
    binner_versions_text = af.canonical_json(evidence["binner_versions"]).decode("utf-8")
    context_id: str | None = None
    b_key: str | None = None
    b_index: int | None = None
    b_attempt_id: str | None = None
    recovered_bin_count: int | None = None
    context_row: dict[str, str] | None = None
    b_attempt_row: dict[str, str] | None = None

    if assembly_id_value is not None:
        context_id = binning_context_id(assembly_id_value, b_config)
        context_row = _empty_row(
            BINNING_CONTEXT_SCHEMA,
            binning_context_id=context_id,
            assembly_id=assembly_id_value,
            sample_id=sample_id_value,
            binning_config_digest=b_config,
            pipeline=evidence["pipeline"],
            pipeline_version=evidence["pipeline_version"],
            binning_params_digest=b_params_digest,
            binner_versions=binner_versions_text,
            normalization_version=AF_FASTA_VERSION,
            identity_impl_version=IDENTITY_IMPL_VERSION,
            created_at=created_at,
        )
        b_key = binning_allocation_key(submission_id, context_id)
        b_index = allocate_attempt_index(base_root, "binning", b_key)
        b_attempt_id = binning_attempt_id(submission_id, request_digest, b_index, context_id)
        if binning_status in {"SUCCESS", "ZERO_BINS"}:
            raw_count = metadata_data.get("recovered_bin_count")
            if isinstance(raw_count, bool) or not isinstance(raw_count, int) or raw_count < 0:
                raise Phase3IdentityError(
                    "recovered_bin_count must be a non-negative integer"
                )
            recovered_bin_count = raw_count
            if binning_status == "SUCCESS" and recovered_bin_count < 1:
                raise Phase3IdentityError("SUCCESS binning requires at least one recovered bin")
            if binning_status == "ZERO_BINS" and recovered_bin_count != 0:
                raise Phase3IdentityError("ZERO_BINS requires a recovered_bin_count of zero")
        if binning_status == "FAILED" and not (failure_code or failure_message):
            raise Phase3IdentityError("FAILED binning requires failure details")
        if binning_status == "SKIPPED" and not skip_reason:
            raise Phase3IdentityError("SKIPPED binning requires an explicit reason")
        b_attempt_row = _empty_row(
            BINNING_ATTEMPT_SCHEMA,
            binning_attempt_id=b_attempt_id,
            submission_id=submission_id,
            sample_id=sample_id_value,
            request_digest=request_digest,
            attempt_index=b_index,
            binning_allocation_key=b_key,
            binning_context_id=context_id,
            assembly_attempt_id=a_attempt_id,
            binning_status=binning_status,
            recovered_bin_count="" if recovered_bin_count is None else recovered_bin_count,
            failure_code=failure_code or "",
            failure_message=failure_message or "",
            skip_reason=skip_reason or "",
            identity_impl_version=IDENTITY_IMPL_VERSION,
            created_at=created_at,
            completed_at=created_at,
        )
    elif binning_status in {"SUCCESS", "ZERO_BINS"}:
        raise Phase3IdentityError(
            f"binning_status {binning_status!r} requires a successful assembly"
        )

    to_write: dict[str, list[dict[str, str]]] = {
        ASSEMBLY_ATTEMPT_SCHEMA.filename: [a_attempt_row],
    }
    if context_row is not None:
        to_write[BINNING_CONTEXT_SCHEMA.filename] = [context_row]
    if b_attempt_row is not None:
        to_write[BINNING_ATTEMPT_SCHEMA.filename] = [b_attempt_row]
    if object_info is not None:
        to_write[SEQUENCE_OBJECT_SCHEMA.filename] = [
            _empty_row(
                SEQUENCE_OBJECT_SCHEMA,
                normalization_version=object_info["normalization_version"],
                content_digest=object_info["content_digest"],
                object_path=object_info["object_path"],
                byte_size=object_info["byte_size"],
                identity_impl_version=IDENTITY_IMPL_VERSION,
                created_at=created_at,
            )
        ]
    if assembly_row is not None:
        to_write[ASSEMBLY_TABLE_SCHEMA.filename] = [assembly_row]

    write_results: dict[str, Any] = {}
    for filename in sorted(to_write):
        write_results[filename] = upsert_tsv_rows(
            outputs / filename, SCHEMA_BY_FILENAME[filename], to_write[filename]
        )

    tables = {
        filename: read_tsv_rows(outputs / filename, SCHEMA_BY_FILENAME[filename])
        for filename in sorted(SCHEMA_BY_FILENAME)
    }
    validate_phase3_tables(base_root, tables)

    payload = {
        "command": "finalize-phase3",
        "contract_version": PHASE3_CONTRACT_VERSION,
        "identity_impl_version": IDENTITY_IMPL_VERSION,
        "submission_id": submission_id,
        "sample_id": sample_id_value,
        "request_digest": request_digest,
        "params_digest": params_digest_value,
        "assembly_params_digest": a_params_digest,
        "binning_params_digest": b_params_digest,
        "assembly_config_digest": a_config,
        "binning_config_digest": b_config,
        "assembly_attempt": {
            "assembly_attempt_id": a_attempt_id,
            "attempt_index": a_index,
            "allocation_key": a_key,
            "status": assembly_status,
            "assembly_generated": assembly_generated,
            "assembly_id": assembly_id_value,
        },
        "binning": {
            "binning_context_id": context_id,
            "binning_attempt_id": b_attempt_id,
            "attempt_index": b_index,
            "allocation_key": b_key,
            "status": binning_status,
            "recovered_bin_count": recovered_bin_count,
        },
        "sequence_object": object_info,
        "execution_evidence": evidence,
        "artifacts": write_results,
        "validated": True,
    }
    return payload


def validate_phase3_tables(
    root: Path, tables: Mapping[str, Sequence[Mapping[str, str]]]
) -> None:
    """Cross-check attempt lifecycle, digests, object integrity, and lineage."""
    base_root = Path(root)
    assembly_rows = list(tables.get(ASSEMBLY_TABLE_SCHEMA.filename, ()))
    assembly_attempts = list(tables.get(ASSEMBLY_ATTEMPT_SCHEMA.filename, ()))
    contexts = list(tables.get(BINNING_CONTEXT_SCHEMA.filename, ()))
    binning_attempts = list(tables.get(BINNING_ATTEMPT_SCHEMA.filename, ()))
    objects = list(tables.get(SEQUENCE_OBJECT_SCHEMA.filename, ()))

    for schema, rows in (
        (ASSEMBLY_TABLE_SCHEMA, assembly_rows),
        (ASSEMBLY_ATTEMPT_SCHEMA, assembly_attempts),
        (BINNING_CONTEXT_SCHEMA, contexts),
        (BINNING_ATTEMPT_SCHEMA, binning_attempts),
        (SEQUENCE_OBJECT_SCHEMA, objects),
    ):
        validate_tsv_rows(schema, rows)

    assemblies_by_id = {row["assembly_id"]: row for row in assembly_rows}
    attempts_by_id = {row["assembly_attempt_id"]: row for row in assembly_attempts}
    contexts_by_id = {row["binning_context_id"]: row for row in contexts}
    objects_by_key = {
        (row["normalization_version"], row["content_digest"]): row for row in objects
    }

    for attempt in assembly_attempts:
        expected_attempt_id = assembly_attempt_id(
            attempt["submission_id"],
            attempt["request_digest"],
            _parse_positive_int(attempt["attempt_index"], "attempt_index"),
            attempt["sample_id"],
            attempt["assembly_config_digest"],
        )
        if attempt["assembly_attempt_id"] != expected_attempt_id:
            raise Phase3IdentityError("assembly_attempt_id does not match its formula")
        expected_key = assembly_allocation_key(
            attempt["submission_id"],
            attempt["sample_id"],
            attempt["assembly_config_digest"],
        )
        if attempt["assembly_allocation_key"] != expected_key:
            raise Phase3IdentityError("assembly allocation key does not match its formula")
        status = _require_text(attempt["status"], "assembly status")
        if status not in ASSEMBLY_STATUSES:
            raise Phase3IdentityError(f"unsupported assembly status: {status!r}")
        generated = _parse_bool(attempt["assembly_generated"], "assembly_generated")
        if status == "SUCCESS":
            if not attempt["assembly_id"]:
                raise Phase3IdentityError("SUCCESS assembly requires assembly_id")
            artifact = assemblies_by_id.get(attempt["assembly_id"])
            if artifact is None:
                raise Phase3IdentityError("SUCCESS assembly has no registered artifact")
            if artifact["sample_id"] != attempt["sample_id"]:
                raise Phase3IdentityError("assembly artifact sample mismatch")
            if artifact["assembly_config_digest"] != attempt["assembly_config_digest"]:
                raise Phase3IdentityError("assembly artifact config mismatch")
            recomputed_config = assembly_config_digest(
                artifact["pipeline"],
                artifact["pipeline_version"],
                artifact["assembly_params_digest"],
            )
            if recomputed_config != artifact["assembly_config_digest"]:
                raise Phase3IdentityError("assembly_config_digest does not match its formula")
            object_row = objects_by_key.get(
                (artifact["normalization_version"], artifact["assembly_content_digest"])
            )
            if object_row is None:
                raise Phase3IdentityError("assembly content object is not registered")
            object_path = base_root / object_row["object_path"]
            if not object_path.is_file():
                raise Phase3IdentityError(f"assembly object is missing: {object_path}")
            content = object_path.read_bytes()
            try:
                normalized = af.normalize_fasta(content)
            except Exception as exc:
                raise Phase3IdentityError(f"stored assembly object is invalid: {exc}") from exc
            if af.H_bytes(normalized) != artifact["assembly_content_digest"]:
                raise Phase3IdentityError("stored assembly object digest mismatch")
            expected_assembly_id = assembly_id(
                artifact["sample_id"],
                artifact["assembly_config_digest"],
                artifact["assembly_content_digest"],
            )
            if expected_assembly_id != artifact["assembly_id"]:
                raise Phase3IdentityError("assembly_id does not match its formula")
        else:
            if attempt["assembly_id"]:
                raise Phase3IdentityError(f"{status} assembly must not have assembly_id")
            if status == "FAILED" and not attempt["failure_code"] and not attempt["failure_message"]:
                raise Phase3IdentityError("FAILED assembly has no failure details")
            if status == "SKIPPED" and not attempt["skip_reason"]:
                raise Phase3IdentityError("SKIPPED assembly has no skip reason")
        del generated

    for context in contexts:
        versions = af.parse_json_strict(context["binner_versions"].encode("utf-8"))
        recomputed_config = binning_config_digest(
            context["pipeline"],
            context["pipeline_version"],
            context["binning_params_digest"],
            versions,
        )
        if recomputed_config != context["binning_config_digest"]:
            raise Phase3IdentityError("binning_config_digest does not match its formula")
        if context["assembly_id"]:
            expected_context_id = binning_context_id(
                context["assembly_id"], context["binning_config_digest"]
            )
            if expected_context_id != context["binning_context_id"]:
                raise Phase3IdentityError("binning_context_id does not match its formula")

    for attempt in binning_attempts:
        expected_attempt_id = binning_attempt_id(
            attempt["submission_id"],
            attempt["request_digest"],
            _parse_positive_int(attempt["attempt_index"], "attempt_index"),
            attempt["binning_context_id"],
        )
        if attempt["binning_attempt_id"] != expected_attempt_id:
            raise Phase3IdentityError("binning_attempt_id does not match its formula")
        expected_key = binning_allocation_key(
            attempt["submission_id"], attempt["binning_context_id"]
        )
        if attempt["binning_allocation_key"] != expected_key:
            raise Phase3IdentityError("binning allocation key does not match its formula")
        context = contexts_by_id.get(attempt["binning_context_id"])
        if context is None:
            raise Phase3IdentityError("binning attempt references an unknown context")
        if context["sample_id"] != attempt["sample_id"]:
            raise Phase3IdentityError("binning attempt sample does not match its context")
        parent_attempt = attempts_by_id.get(attempt["assembly_attempt_id"])
        if parent_attempt is None:
            raise Phase3IdentityError("binning attempt references an unknown assembly attempt")
        if parent_attempt["status"] != "SUCCESS":
            raise Phase3IdentityError(
                "every binning attempt must reference a successful assembly attempt"
            )
        if parent_attempt["sample_id"] != attempt["sample_id"]:
            raise Phase3IdentityError("binning attempt sample does not match assembly attempt")
        if not context["assembly_id"]:
            raise Phase3IdentityError("successful assembly lineage requires assembly_id")
        if parent_attempt["assembly_id"] != context["assembly_id"]:
            raise Phase3IdentityError(
                "binning context assembly is not the assembly produced by its attempt"
            )
        status = _require_text(attempt["binning_status"], "binning status")
        if status not in BINNING_STATUSES:
            raise Phase3IdentityError(f"unsupported binning status: {status!r}")
        count = _parse_positive_int(
            attempt["recovered_bin_count"],
            "recovered_bin_count",
            allow_empty=True,
            allow_zero=True,
        )
        if status == "SUCCESS":
            if count is None or count < 1:
                raise Phase3IdentityError("SUCCESS binning requires at least one bin")
        elif status == "ZERO_BINS":
            if count != 0:
                raise Phase3IdentityError("ZERO_BINS must have zero recovered bins")
        else:
            if count is not None:
                raise Phase3IdentityError(f"{status} binning must not report bins")
            if status == "FAILED" and not attempt["failure_code"] and not attempt["failure_message"]:
                raise Phase3IdentityError("FAILED binning has no failure details")
            if status == "SKIPPED" and not attempt["skip_reason"]:
                raise Phase3IdentityError("SKIPPED binning has no skip reason")


def _bool_text(value: bool) -> str:
    return "true" if value else "false"


def _optional_text(value: object, name: str) -> str | None:
    if value is None or value == "":
        return None
    return _require_text(value, name)


def _utc_now() -> str:
    import datetime

    return datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat()


__all__ = [
    "AF_FASTA_VERSION",
    "ALL_STAGES",
    "ASSEMBLY_ATTEMPT_SCHEMA",
    "ASSEMBLY_STATUSES",
    "ASSEMBLY_TABLE_SCHEMA",
    "BINNING_ATTEMPT_SCHEMA",
    "BINNING_CONTEXT_SCHEMA",
    "BINNING_STATUSES",
    "IDENTITY_IMPL_VERSION",
    "PHASE3_CONTRACT_VERSION",
    "PHASE3_SCHEMAS",
    "SCHEMA_BY_FILENAME",
    "SEQUENCE_OBJECT_SCHEMA",
    "STAGE_PARAMETERS",
    "Phase3IdentityError",
    "allocate_attempt_index",
    "assembly_allocation_key",
    "assembly_attempt_id",
    "assembly_config_digest",
    "assembly_id",
    "assembly_params_digest",
    "binning_allocation_key",
    "binning_attempt_id",
    "binning_config_digest",
    "binning_context_id",
    "binning_params_digest",
    "canonicalize_path",
    "finalize_phase3",
    "normalize_binner_versions",
    "normalize_resolved_parameters",
    "publish_sequence_object",
    "qc_params_digest",
    "read_tsv_rows",
    "require_identity_root",
    "require_isolated_identity_root",
    "taxonomy_params_digest",
    "upsert_tsv_rows",
    "validate_execution_evidence",
    "validate_phase3_tables",
]
