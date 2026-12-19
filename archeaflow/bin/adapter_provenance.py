#!/usr/bin/env python3
"""Publish an adapter-declared provenance artifact into its result bundle.

The parent consumes a standardized ``adapter_result.yml`` envelope from every
adapter. Taxprofiler registers a provenance YAML and declares it in
``outputs.provenance.path`` (also mirrored in ``metadata.provenance_path``);
MAG and FUNCScan currently record ``register_provenance`` as
``NOT_IMPLEMENTED``. This transport copies a declared provenance file into the
adapter result bundle without interpreting or rewriting it, so the parent's
published result carries the child's provenance automatically instead of
relying on a manual copy.

Only the provenance YAML is copied (never databases or large result trees).
The copy is atomic (temporary file in the destination directory + rename) and
the file is accepted only when it is a small YAML mapping. The copied document
keeps its own ``run_id`` and child pipeline/session identity untouched; the
returned manifest records the adapter envelope's run_id separately, so parent
and child identities are never merged.

Every outcome is reported with a distinct status so a caller can tell a
published provenance from an adapter that never implemented one, a missing
declaration, a failed child, or a rejected file. Nothing is fabricated.
"""
from __future__ import annotations

import hashlib
import os
import shutil
import tempfile
from typing import Any, Iterable, Mapping, Optional

import yaml

MAX_PROVENANCE_BYTES = 1024 * 1024
PROVENANCE_DIR = "provenance"
YAML_SUFFIXES = (".yml", ".yaml")

PUBLISHED = "PUBLISHED"
NOT_IMPLEMENTED = "NOT_IMPLEMENTED"
NOT_REACHED = "NOT_REACHED"
NOT_APPLICABLE = "NOT_APPLICABLE"
MISSING = "MISSING"
FAILED = "FAILED"
INVALID = "INVALID"
REJECTED = "REJECTED"


class ProvenanceRejected(ValueError):
    """A provenance file was refused by a transport guard (size, containment)."""


class ProvenanceInvalid(ValueError):
    """A provenance file is not a usable YAML mapping."""


def _declared(envelope: Mapping[str, Any]) -> tuple[Optional[str], Optional[str]]:
    outputs = envelope.get("outputs")
    if isinstance(outputs, Mapping):
        provenance = outputs.get("provenance")
        if isinstance(provenance, Mapping):
            path = provenance.get("path")
            status = provenance.get("status")
            path = path.strip() if isinstance(path, str) and path.strip() else None
            status = status.strip() if isinstance(status, str) and status.strip() else None
            if path or status:
                return path, status
    metadata = envelope.get("metadata")
    if isinstance(metadata, Mapping):
        path = metadata.get("provenance_path")
        if isinstance(path, str) and path.strip():
            return path.strip(), None
    return None, None


def _contained(candidate: str, roots: Iterable[str]) -> bool:
    resolved = os.path.realpath(candidate)
    for root in roots:
        root_real = os.path.realpath(root)
        try:
            if resolved == root_real or os.path.commonpath([resolved, root_real]) == root_real:
                return True
        except ValueError:
            continue
    return False


def _record(
    envelope: Mapping[str, Any],
    status: str,
    *,
    reason: str = "",
    declared_path: Optional[str] = None,
    declared_status: Optional[str] = None,
    published_path: str = "",
    size_bytes: Optional[int] = None,
    sha256: Optional[str] = None,
) -> dict[str, Any]:
    return {
        "status": status,
        "declared_status": declared_status,
        "declared_path": declared_path,
        "published_path": published_path,
        "filename": os.path.basename(published_path) if published_path else "",
        "size_bytes": size_bytes,
        "sha256": sha256,
        "adapter_run_id": envelope.get("run_id"),
        "pipeline": envelope.get("pipeline"),
        "identity": "copied_verbatim",
        "reason": reason,
    }


def _validate_and_copy(source: str, destination_dir: str, basename: str) -> tuple[int, str]:
    size = os.path.getsize(source)
    if size > MAX_PROVENANCE_BYTES:
        raise ProvenanceRejected(
            f"provenance file is {size} bytes, above the {MAX_PROVENANCE_BYTES}-byte limit"
        )
    with open(source, "rb") as fh:
        payload = fh.read(MAX_PROVENANCE_BYTES + 1)
    if len(payload) > MAX_PROVENANCE_BYTES:
        raise ProvenanceRejected(
            f"provenance file exceeds the {MAX_PROVENANCE_BYTES}-byte limit"
        )
    try:
        document = yaml.safe_load(payload.decode("utf-8"))
    except (UnicodeDecodeError, yaml.YAMLError) as exc:
        raise ProvenanceInvalid(f"provenance file is not valid YAML: {exc}") from exc
    if not isinstance(document, dict):
        raise ProvenanceInvalid("provenance YAML is not a mapping")

    os.makedirs(destination_dir, exist_ok=True)
    fd, temp_path = tempfile.mkstemp(
        prefix=f".{basename}.", suffix=".tmp", dir=destination_dir
    )
    try:
        with os.fdopen(fd, "wb") as out:
            out.write(payload)
            out.flush()
            os.fsync(out.fileno())
        try:
            shutil.copymode(source, temp_path)
        except OSError:
            pass
        os.replace(temp_path, os.path.join(destination_dir, basename))
    except BaseException:
        try:
            os.unlink(temp_path)
        except OSError:
            pass
        raise
    return len(payload), hashlib.sha256(payload).hexdigest()


def publish_provenance(
    envelope: Mapping[str, Any],
    bundle_dir: str,
    *,
    roots: Optional[Iterable[str]] = None,
    success: Optional[bool] = None,
) -> dict[str, Any]:
    """Publish the provenance declared by ``envelope`` into ``bundle_dir``.

    Returns a machine-readable manifest record. The function never raises for
    an absent/invalid/rejected provenance; those are recorded as statuses. It
    only publishes when the adapter result is a full success (``success`` or
    the envelope's own ``adapter_status`` == OK and
    ``execution_status`` == SUCCESS) and the declared file exists, is within
    ``roots`` (default: outdir and work_dir), is at most 1 MiB, and parses as a
    YAML mapping.
    """
    if success is None:
        success = (
            envelope.get("adapter_status") == "OK"
            and envelope.get("execution_status") == "SUCCESS"
        )
    lifecycle = envelope.get("lifecycle")
    lifecycle_status = lifecycle.get("register_provenance") if isinstance(lifecycle, Mapping) else None
    declared_path, declared_status = _declared(envelope)

    if not success:
        return _record(
            envelope,
            NOT_APPLICABLE,
            reason="adapter result is not a successful execution",
            declared_path=declared_path,
            declared_status=declared_status,
        )

    if declared_status is not None and declared_status.upper() != "SUCCESS":
        status = declared_status.upper()
        if status not in (NOT_IMPLEMENTED, NOT_REACHED, NOT_APPLICABLE, FAILED):
            status = FAILED
        return _record(
            envelope,
            status,
            reason=f"adapter declared provenance status {declared_status!r}",
            declared_path=declared_path,
            declared_status=declared_status,
        )

    if declared_path is None:
        if lifecycle_status in (NOT_IMPLEMENTED, NOT_REACHED):
            return _record(
                envelope,
                lifecycle_status,
                reason="adapter lifecycle reports provenance registration is not available",
                declared_status=declared_status,
            )
        if lifecycle_status == "SUCCESS":
            return _record(
                envelope,
                MISSING,
                reason="adapter lifecycle reports provenance SUCCESS but declared no path",
                declared_status=declared_status,
            )
        return _record(
            envelope,
            NOT_APPLICABLE,
            reason="adapter declares no provenance artifact",
            declared_status=declared_status,
        )

    if roots is None:
        roots = [
            value
            for value in (envelope.get("outdir"), envelope.get("work_dir"))
            if isinstance(value, str) and value.strip()
        ]
    if not _contained(declared_path, roots):
        return _record(
            envelope,
            REJECTED,
            reason="declared provenance path is outside outdir/work_dir",
            declared_path=declared_path,
            declared_status=declared_status,
        )
    if not os.path.isfile(declared_path):
        return _record(
            envelope,
            MISSING,
            reason="declared provenance file does not exist",
            declared_path=declared_path,
            declared_status=declared_status,
        )

    basename = os.path.basename(declared_path)
    if not basename or basename in (".", "..") or "\x00" in basename:
        return _record(
            envelope,
            REJECTED,
            reason="declared provenance filename is not a safe path component",
            declared_path=declared_path,
            declared_status=declared_status,
        )
    if not basename.lower().endswith(YAML_SUFFIXES):
        return _record(
            envelope,
            INVALID,
            reason="declared provenance file is not a YAML file",
            declared_path=declared_path,
            declared_status=declared_status,
        )

    try:
        size, digest = _validate_and_copy(
            declared_path, os.path.join(bundle_dir, PROVENANCE_DIR), basename
        )
    except (OSError, ProvenanceRejected, ProvenanceInvalid) as exc:
        status = INVALID if isinstance(exc, ProvenanceInvalid) else REJECTED
        return _record(
            envelope,
            status,
            reason=str(exc),
            declared_path=declared_path,
            declared_status=declared_status,
        )

    return _record(
        envelope,
        PUBLISHED,
        declared_path=declared_path,
        declared_status=declared_status,
        published_path=os.path.join(PROVENANCE_DIR, basename),
        size_bytes=size,
        sha256=digest,
    )
