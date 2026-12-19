"""Runtime provenance for the installed shared identity wheel."""

from __future__ import annotations

import os
import tempfile
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from .cjson import canonical_json
from .digests import H_bytes, require_sha256_hex
from .validation import require_nonempty_text
from .version import IMPLEMENTATION_NAME, REFERENCE_PYTHON_VERSION, VERSION

DISTRIBUTION_NAME = "archeaflow_identity"


def wheel_sha256(wheel_path: str | Path) -> str:
    path = Path(wheel_path)
    if not path.is_file():
        raise FileNotFoundError(f"wheel not found: {path}")
    return H_bytes(path.read_bytes())


def build_provenance_payload(
    wheel_path: str | Path,
    *,
    package_version: str = VERSION,
    python_version: str = REFERENCE_PYTHON_VERSION,
) -> dict[str, Any]:
    """Build a canonical-JSON-serializable wheel provenance record."""
    digest = wheel_sha256(wheel_path)
    return {
        "implementation": IMPLEMENTATION_NAME,
        "distribution": DISTRIBUTION_NAME,
        "package_version": require_nonempty_text(package_version, "package_version"),
        "python_version": require_nonempty_text(python_version, "python_version"),
        "wheel_name": Path(wheel_path).name,
        "wheel_sha256": digest,
    }


def validate_provenance_payload(payload: Mapping[str, Any]) -> dict[str, Any]:
    expected = {
        "implementation": IMPLEMENTATION_NAME,
        "distribution": DISTRIBUTION_NAME,
    }
    for key, value in expected.items():
        if payload.get(key) != value:
            raise ValueError(f"provenance {key} must be {value!r}")
    require_sha256_hex(payload.get("wheel_sha256"), "wheel_sha256")
    for key in ("package_version", "python_version", "wheel_name"):
        require_nonempty_text(payload.get(key), key)
    return dict(payload)


def write_provenance(path: str | Path, payload: Mapping[str, Any]) -> Path:
    """Atomically publish one provenance record as canonical JSON."""
    record = validate_provenance_payload(payload)
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{destination.name}.", suffix=".tmp", dir=str(destination.parent)
    )
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(canonical_json(record) + b"\n")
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
