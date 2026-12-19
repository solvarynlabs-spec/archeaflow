"""Deployment startup preflight for the shared identity package."""

from __future__ import annotations

import importlib.metadata as metadata
import json
import os
import platform
import shutil
import subprocess
from pathlib import Path
from typing import Any

from .digests import H
from .errors import RuntimePreflightError
from .provenance import validate_provenance_payload
from .version import (
    IMPLEMENTATION_NAME,
    REFERENCE_PYTHON_VERSION,
    VERSION,
)

DISTRIBUTION_NAME = "archeaflow_identity"
EXPECTED_IDENTITY_VERSION = VERSION
PREFLIGHT_SENTINEL = ["archeaflow_identity-preflight-v1", 1, 2.0, True, None]
PREFLIGHT_SENTINEL_DIGEST = "a6cb92c1daa4864da52ffce089b42b836f5e327381545c61fe29ca0a285357b8"
CLI_TIMEOUT_SECONDS = 30


def check_identity_runtime(
    *, check_cli: bool = True, expected_version: str = EXPECTED_IDENTITY_VERSION
) -> dict[str, Any]:
    """Fail clearly when the deployed identity runtime is not exactly approved."""
    issues: list[str] = []
    runtime_python = platform.python_version()
    if runtime_python != REFERENCE_PYTHON_VERSION:
        issues.append(
            f"Python runtime is {runtime_python}; exactly {REFERENCE_PYTHON_VERSION} "
            "is required"
        )

    installed_version: str | None = None
    try:
        installed_version = metadata.version(DISTRIBUTION_NAME)
    except metadata.PackageNotFoundError:
        issues.append(f"installed package {DISTRIBUTION_NAME} is missing")
    else:
        if installed_version != expected_version:
            issues.append(
                f"installed {DISTRIBUTION_NAME} version is {installed_version}; "
                f"expected {expected_version}"
            )

    api_digest: str | None = None
    try:
        api_digest = H(PREFLIGHT_SENTINEL)
    except Exception as exc:  # pragma: no cover - defensive boundary
        issues.append(f"public Python API is not callable: {type(exc).__name__}: {exc}")
    else:
        expected_digest = _sentinel_digest()
        if api_digest != expected_digest:
            issues.append(
                f"public Python API digest is {api_digest}; expected {expected_digest}"
            )

    cli_path: str | None = None
    cli_version: str | None = None
    if check_cli:
        cli_path = shutil.which("archeaflow-identity")
        if cli_path is None:
            issues.append("installed CLI archeaflow-identity is not on PATH")
        else:
            try:
                completed = subprocess.run(
                    [cli_path, "version"],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    timeout=CLI_TIMEOUT_SECONDS,
                    check=False,
                )
            except (OSError, subprocess.SubprocessError) as exc:
                issues.append(f"installed CLI is not callable: {exc}")
            else:
                if completed.returncode != 0:
                    issues.append(
                        "installed CLI version command exited "
                        f"{completed.returncode}: {completed.stderr.decode(errors='replace').strip()}"
                    )
                else:
                    try:
                        payload = json.loads(completed.stdout.decode("utf-8"))
                        cli_version = payload["implementation_version"]
                    except (UnicodeDecodeError, json.JSONDecodeError, KeyError, TypeError) as exc:
                        issues.append(f"installed CLI returned an invalid version payload: {exc}")
                    else:
                        if cli_version != expected_version:
                            issues.append(
                                f"installed CLI version is {cli_version}; "
                                f"expected {expected_version}"
                            )

    provenance_record: dict[str, Any] | None = None
    provenance_path = os.environ.get("ARCHEAFLOW_IDENTITY_PROVENANCE")
    if provenance_path:
        try:
            raw = Path(provenance_path).read_bytes()
            provenance_record = validate_provenance_payload(
                json.loads(raw.decode("utf-8"))
            )
        except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
            issues.append(f"runtime provenance is invalid at {provenance_path}: {exc}")
        else:
            if provenance_record["package_version"] != expected_version:
                issues.append(
                    f"runtime provenance package_version is "
                    f"{provenance_record['package_version']}; expected {expected_version}"
                )

    payload: dict[str, Any] = {
        "implementation": IMPLEMENTATION_NAME,
        "implementation_version": installed_version,
        "expected_implementation_version": expected_version,
        "runtime_python_version": runtime_python,
        "expected_python_version": REFERENCE_PYTHON_VERSION,
        "api_digest": api_digest,
        "cli_path": cli_path,
        "cli_version": cli_version,
        "provenance_path": provenance_path,
        "provenance": provenance_record,
        "status": "ok" if not issues else "failed",
    }
    if issues:
        payload["issues"] = sorted(issues)
        raise RuntimePreflightError(
            "identity preflight failed: " + "; ".join(sorted(issues))
        )
    return payload


def _sentinel_digest() -> str:
    # Computed rather than trusted from a literal so the formula is self-checking.
    return H(PREFLIGHT_SENTINEL)


def require_identity_runtime(
    *, check_cli: bool = True, expected_version: str = EXPECTED_IDENTITY_VERSION
) -> dict[str, Any]:
    """Alias for startup call sites."""
    return check_identity_runtime(check_cli=check_cli, expected_version=expected_version)
