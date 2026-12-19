"""Deterministic per-sample input manifests and request digests."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from .cjson import canonical_json
from .digests import H, H_bytes, require_sha256_hex
from .errors import InputManifestError
from .validation import require_nonempty_text

PARAMS_EXECUTION_TAG = "params_execution_v1"
INPUT_MANIFEST_TAG = "input_manifest_v1"
INPUT_ENTRY_TAG = "input_entry_v1"
SAMPLE_REQUEST_TAG = "sample_request_v1"
DEFAULT_SLOT_TOKEN = "default"
R1_ROLE = "R1"
R2_ROLE = "R2"


@dataclass(frozen=True)
class InputFile:
    """Logical input row; paths and timestamps are deliberately absent."""

    sample_id: str
    role: str
    content_digest: str
    media_type: str
    slot_token: str | None = None

    def __post_init__(self) -> None:
        _require_plain_text(self.sample_id, "sample_id")
        _require_plain_text(self.role, "role")
        _require_plain_text(self.media_type, "media_type")
        require_sha256_hex(self.content_digest, "content_digest")
        if self.slot_token is not None:
            _require_plain_text(self.slot_token, "slot_token")


def _require_plain_text(value: object, name: str) -> str:
    text = require_nonempty_text(value, name)
    for char in "\t\r\n":
        if char in text:
            raise InputManifestError(f"{name} must not contain tabs or newlines")
    return text


def content_digest_from_bytes(content: bytes) -> str:
    """Return the raw-byte digest for an exact FASTQ/file byte string."""
    return H_bytes(content)


def infer_media_type(content: bytes) -> str:
    """Infer a stable media type from content bytes only, never from a filename."""
    if type(content) is not bytes:
        raise TypeError("content must be bytes")
    if content.startswith(b"\x1f\x8b"):
        return "application/gzip"
    return "text/plain"


def input_file_from_mapping(value: object) -> InputFile:
    """Build an InputFile from an InputFile or a plain JSON-compatible mapping."""
    if isinstance(value, InputFile):
        return value
    if not isinstance(value, Mapping):
        raise InputManifestError("input row must be an InputFile or mapping")
    content = value.get("content")
    content_digest = value.get("content_digest")
    if content is not None:
        if type(content) is not bytes:
            raise InputManifestError("input row 'content' must be bytes")
        content_digest = content_digest_from_bytes(content)
    if content_digest is None:
        raise InputManifestError("input row requires content or content_digest")
    media_type = value.get("media_type")
    if media_type is None and content is not None:
        media_type = infer_media_type(content)
    return InputFile(
        sample_id=value.get("sample_id"),
        role=value.get("role"),
        content_digest=content_digest,
        media_type=media_type,
        slot_token=value.get("slot_token", value.get("lane_token")),
    )


def params_digest(resolved_parameters: object) -> str:
    """Return H(['params_execution_v1', RESOLVED_PARAMETERS])."""
    return H([PARAMS_EXECUTION_TAG, resolved_parameters])


def _assign_slot_tokens(inputs: Sequence[InputFile]) -> list[InputFile]:
    if not inputs:
        raise InputManifestError("input manifest must contain at least one entry")

    explicit = [item for item in inputs if item.slot_token is not None]
    implicit = [item for item in inputs if item.slot_token is None]
    if explicit and implicit:
        raise InputManifestError(
            "slot assignments must be all explicit or all implicit; missing "
            "slot_token while other inputs declare one"
        )

    if implicit:
        if len(inputs) == 1:
            token = DEFAULT_SLOT_TOKEN
        elif len(inputs) == 2 and {
            item.role.upper() for item in inputs
        } == {R1_ROLE, R2_ROLE}:
            token = DEFAULT_SLOT_TOKEN
        else:
            raise InputManifestError(
                "multiple same-role or more than two inputs require explicit "
                "distinct slot_token values"
            )
        assigned = [
            InputFile(
                sample_id=item.sample_id,
                role=item.role,
                content_digest=item.content_digest,
                media_type=item.media_type,
                slot_token=token,
            )
            for item in inputs
        ]
    else:
        assigned = list(inputs)

    seen: set[tuple[str, str]] = set()
    for item in assigned:
        assert item.slot_token is not None
        key = (item.slot_token, item.role.upper())
        if key in seen:
            raise InputManifestError(
                f"duplicate slot assignment token={item.slot_token!r} "
                f"role={item.role!r}"
            )
        seen.add(key)
    return assigned


def build_input_entry(item: InputFile) -> list[str]:
    """Return one canonical input entry list."""
    assert item.slot_token is not None
    return [
        INPUT_ENTRY_TAG,
        item.sample_id,
        item.role,
        item.slot_token,
        item.content_digest,
        item.media_type,
    ]


def input_entry_sort_key(entry: Sequence[str]) -> bytes:
    """Exact canonical sort comparator for input-manifest entries.

    Entries are compared by the lexicographic byte order of their AF-CJSON-1
    ``canonical_json`` serialization. No path, basename, timestamp, or session
    metadata is present in an entry, and Python's stable sort is used only for
    byte-identical entries (which also require duplicate slot assignments and
    are rejected by :func:`_assign_slot_tokens`).
    """
    return canonical_json(entry)


def sample_input_manifest(inputs: Sequence[object]) -> list[list[str]]:
    """Return ['input_manifest_v1', sorted_entries] for one biological sample."""
    parsed = [input_file_from_mapping(value) for value in inputs]
    sample_ids = {item.sample_id for item in parsed}
    if len(sample_ids) != 1:
        raise InputManifestError(
            "one sample input manifest cannot contain multiple sample IDs: "
            f"{sorted(sample_ids)!r}"
        )
    assigned = _assign_slot_tokens(parsed)
    entries = [build_input_entry(item) for item in assigned]
    return [INPUT_MANIFEST_TAG, sorted(entries, key=input_entry_sort_key)]


def sample_request_digest(
    adapter: str,
    pipeline: str,
    pipeline_version: str,
    sample_id_value: str,
    inputs: Sequence[object],
    params: object,
) -> str:
    """Return the deterministic per-sample adapter request digest."""
    adapter = _require_plain_text(adapter, "adapter")
    pipeline = _require_plain_text(pipeline, "pipeline")
    pipeline_version = _require_plain_text(pipeline_version, "pipeline_version")
    sample_id_value = _require_plain_text(sample_id_value, "sample_id")
    manifest = sample_input_manifest(inputs)
    return H(
        [
            SAMPLE_REQUEST_TAG,
            adapter,
            pipeline,
            pipeline_version,
            sample_id_value,
            manifest,
            params_digest(params),
        ]
    )


def sample_request_digest_from_mapping(value: Mapping[str, Any]) -> str:
    """CLI-friendly wrapper that accepts one JSON-compatible request mapping."""
    if not isinstance(value, Mapping):
        raise InputManifestError("sample request must be a mapping")
    return sample_request_digest(
        adapter=value.get("adapter"),
        pipeline=value.get("pipeline"),
        pipeline_version=value.get("pipeline_version"),
        sample_id_value=value.get("sample_id"),
        inputs=value.get("inputs", ()),
        params=value.get("params"),
    )
