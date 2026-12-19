"""Deterministic machine-readable CLI bridge for ArcheaFlow Identity v1."""

from __future__ import annotations

import argparse
import platform
import sys
from pathlib import Path
from typing import Any, Callable

from .cjson import canonical_json, parse_json_strict
from .digests import H, H_bytes, sha256_hex
from .errors import IdentityError
from .fasta import fasta_digest, normalize_fasta
from .identities import input_genome_id, mag_genome_id, sample_id
from .labels import AF_LABEL_VERSION, normalize_label
from .manifests import params_digest, sample_request_digest_from_mapping
from .preflight import check_identity_runtime
from .resolution import (
    biosample_policy_from_mapping,
    resolve_sample_identity,
)
from .submissions import new_submission_id, submission_request_fingerprint
from .version import (
    AF_CJSON_VERSION,
    AF_FASTA_VERSION,
    IMPLEMENTATION_NAME,
    REFERENCE_PYTHON_VERSION,
    VERSION,
)


def _emit(payload: dict[str, Any]) -> None:
    sys.stdout.buffer.write(canonical_json(payload) + b"\n")
    sys.stdout.buffer.flush()


def _read_stdin_bytes() -> bytes:
    return sys.stdin.buffer.read()


def _read_bytes(file_value: str) -> bytes:
    if file_value == "-":
        return _read_stdin_bytes()
    return Path(file_value).read_bytes()


def _load_json_value(args: argparse.Namespace) -> object:
    if args.value is not None:
        return parse_json_strict(args.value)
    if args.stdin:
        return parse_json_strict(_read_stdin_bytes())
    raise IdentityError("provide --value or --stdin")


def _version_payload() -> dict[str, Any]:
    return {
        "implementation": IMPLEMENTATION_NAME,
        "implementation_version": VERSION,
        "reference_python_version": REFERENCE_PYTHON_VERSION,
        "runtime_python_version": platform.python_version(),
        "af_cjson_version": AF_CJSON_VERSION,
        "af_fasta_version": AF_FASTA_VERSION,
        "af_label_version": AF_LABEL_VERSION,
    }


def _with_version(**fields: object) -> dict[str, Any]:
    payload: dict[str, Any] = {"implementation_version": VERSION}
    payload.update(fields)
    return payload


def _cmd_version(args: argparse.Namespace) -> dict[str, Any]:
    del args
    return _version_payload()


def _cmd_canonical_json(args: argparse.Namespace) -> dict[str, Any]:
    value = _load_json_value(args)
    encoded = canonical_json(value)
    return _with_version(
        canonical_json=encoded.decode("utf-8"),
        digest=sha256_hex(encoded),
    )


def _cmd_hash_json(args: argparse.Namespace) -> dict[str, Any]:
    value = _load_json_value(args)
    encoded = canonical_json(value)
    return _with_version(
        digest=H(value),
        canonical_json=encoded.decode("utf-8"),
    )


def _cmd_sha256_bytes(args: argparse.Namespace) -> dict[str, Any]:
    raw = _read_bytes(args.file)
    return _with_version(
        digest=H_bytes(raw),
        byte_size=len(raw),
    )


def _cmd_fasta_normalize(args: argparse.Namespace) -> dict[str, Any]:
    normalized = normalize_fasta(_read_bytes(args.file))
    return _with_version(
        normalized_fasta=normalized.decode("utf-8"),
        digest=H_bytes(normalized),
        byte_size=len(normalized),
    )


def _cmd_fasta_digest(args: argparse.Namespace) -> dict[str, Any]:
    normalized = normalize_fasta(_read_bytes(args.file))
    return _with_version(
        digest=H_bytes(normalized),
        byte_size=len(normalized),
    )


def _cmd_sample_id(args: argparse.Namespace) -> dict[str, Any]:
    return _with_version(
        sample_id=sample_id(args.namespace, args.scope, args.key)
    )


def _cmd_input_genome_id(args: argparse.Namespace) -> dict[str, Any]:
    return _with_version(
        genome_id=input_genome_id(args.sample_id, args.content_digest)
    )


def _cmd_mag_genome_id(args: argparse.Namespace) -> dict[str, Any]:
    return _with_version(
        genome_id=mag_genome_id(args.context_id, args.content_digest)
    )


def _load_json_object(args: argparse.Namespace) -> dict[str, Any]:
    value = _load_json_value(args)
    if not isinstance(value, dict):
        raise IdentityError("expected a JSON object")
    return value


def _cmd_normalize_label(args: argparse.Namespace) -> dict[str, Any]:
    value = _load_json_value(args)
    return _with_version(
        af_label_version=AF_LABEL_VERSION,
        normalized_label=normalize_label(value),
    )


def _cmd_resolve_sample(args: argparse.Namespace) -> dict[str, Any]:
    payload = _load_json_object(args)
    row = payload.get("row", payload)
    policy = biosample_policy_from_mapping(payload.get("biosample_policy"))
    resolved = resolve_sample_identity(row, policy)
    return _with_version(resolved=resolved.to_dict())


def _cmd_params_digest(args: argparse.Namespace) -> dict[str, Any]:
    value = _load_json_value(args)
    params = (
        value.get("resolved_parameters")
        if isinstance(value, dict) and "resolved_parameters" in value
        else value
    )
    return _with_version(digest=params_digest(params))


def _cmd_sample_request_digest(args: argparse.Namespace) -> dict[str, Any]:
    payload = _load_json_object(args)
    return _with_version(digest=sample_request_digest_from_mapping(payload))


def _cmd_new_submission_id(args: argparse.Namespace) -> dict[str, Any]:
    del args
    return _with_version(submission_id=new_submission_id())


def _cmd_submission_fingerprint(args: argparse.Namespace) -> dict[str, Any]:
    payload = _load_json_object(args)
    return _with_version(
        digest=submission_request_fingerprint(payload.get("sample_requests"))
    )


def _cmd_preflight(args: argparse.Namespace) -> dict[str, Any]:
    del args
    return check_identity_runtime()


def _add_json_value_args(parser: argparse.ArgumentParser) -> None:
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--value", help="JSON document supplied as a string")
    group.add_argument(
        "--stdin", action="store_true", help="read JSON document from stdin"
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="archeaflow-identity",
        description="ArcheaFlow Identity v1 deterministic CLI bridge",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    version = subparsers.add_parser("version", help="report implementation version")
    version.set_defaults(handler=_cmd_version)

    canonical = subparsers.add_parser(
        "canonical-json", help="serialize a JSON value under AF-CJSON-1"
    )
    _add_json_value_args(canonical)
    canonical.set_defaults(handler=_cmd_canonical_json)

    hash_json = subparsers.add_parser(
        "hash-json", help="compute H(value) for a structured JSON value"
    )
    _add_json_value_args(hash_json)
    hash_json.set_defaults(handler=_cmd_hash_json)

    sha256_bytes = subparsers.add_parser(
        "sha256-bytes", help="compute SHA-256 of raw bytes"
    )
    sha256_bytes.add_argument("--file", required=True, help="path or - for stdin")
    sha256_bytes.set_defaults(handler=_cmd_sha256_bytes)

    fasta_normalize = subparsers.add_parser(
        "fasta-normalize", help="normalize FASTA bytes under AF-FASTA-1"
    )
    fasta_normalize.add_argument(
        "--file", required=True, help="FASTA path or - for stdin"
    )
    fasta_normalize.set_defaults(handler=_cmd_fasta_normalize)

    fasta_digest = subparsers.add_parser(
        "fasta-digest", help="compute AF-FASTA-1 content digest"
    )
    fasta_digest.add_argument("--file", required=True, help="FASTA path or - for stdin")
    fasta_digest.set_defaults(handler=_cmd_fasta_digest)

    sample = subparsers.add_parser("sample-id", help="compute canonical sample_id")
    sample.add_argument("--namespace", required=True)
    sample.add_argument("--scope", required=True)
    sample.add_argument("--key", required=True)
    sample.set_defaults(handler=_cmd_sample_id)

    input_genome = subparsers.add_parser(
        "input-genome-id", help="compute canonical input genome_id"
    )
    input_genome.add_argument("--sample-id", required=True, dest="sample_id")
    input_genome.add_argument("--content-digest", required=True, dest="content_digest")
    input_genome.set_defaults(handler=_cmd_input_genome_id)

    mag_genome = subparsers.add_parser(
        "mag-genome-id", help="compute canonical MAG genome_id"
    )
    mag_genome.add_argument("--context-id", required=True, dest="context_id")
    mag_genome.add_argument("--content-digest", required=True, dest="content_digest")
    mag_genome.set_defaults(handler=_cmd_mag_genome_id)

    label = subparsers.add_parser(
        "normalize-label", help="normalize a label under AF-LABEL-1"
    )
    _add_json_value_args(label)
    label.set_defaults(handler=_cmd_normalize_label)

    resolve = subparsers.add_parser(
        "resolve-sample", help="resolve one canonical or legacy sample row"
    )
    _add_json_value_args(resolve)
    resolve.set_defaults(handler=_cmd_resolve_sample)

    params = subparsers.add_parser(
        "params-digest", help="compute H(['params_execution_v1', parameters])"
    )
    _add_json_value_args(params)
    params.set_defaults(handler=_cmd_params_digest)

    request = subparsers.add_parser(
        "sample-request-digest", help="compute a deterministic per-sample request digest"
    )
    _add_json_value_args(request)
    request.set_defaults(handler=_cmd_sample_request_digest)

    submission = subparsers.add_parser(
        "new-submission-id", help="generate an independent UUIDv4 submission_id"
    )
    submission.set_defaults(handler=_cmd_new_submission_id)

    fingerprint = subparsers.add_parser(
        "submission-fingerprint", help="fingerprint a logical request set for resume"
    )
    _add_json_value_args(fingerprint)
    fingerprint.set_defaults(handler=_cmd_submission_fingerprint)

    preflight = subparsers.add_parser(
        "preflight", help="verify the installed identity runtime"
    )
    preflight.set_defaults(handler=_cmd_preflight)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    handler: Callable[[argparse.Namespace], dict[str, Any]] = args.handler
    try:
        payload = handler(args)
    except (IdentityError, OSError, TypeError, ValueError) as exc:
        sys.stderr.write(f"archeaflow-identity: {exc}\n")
        return 2
    _emit(payload)
    return 0
