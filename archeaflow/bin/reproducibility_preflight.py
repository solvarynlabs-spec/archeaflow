#!/usr/bin/env python3
"""Parent-workflow reproducibility preflight (Stage 7C.2-C).

This is the single barrier that runs before any nf-core child pipeline is
dispatched. It answers two questions using only local state:

1. Is every required directory database *byte-for-byte* the tree an operator
   enrolled, verified deeply against a manifest authenticated by a digest that
   lives outside both the database and the manifest?
2. Is the locked container set structurally valid and does the engine Nextflow
   will actually use execute on a platform every pin supports?

It deliberately does **not** contact a registry. Ordinary startup performs an
offline lock consistency check and an engine-aware host-platform gate; registry
tag drift is a separate operator-invoked check
(``pin_container_images.py --check``).

Trust model
-----------
The historical R18 fingerprints in ``conf/resource_identity.yml`` are
observations, not trust anchors. This tool never records a manifest, never
updates an expected digest, and never writes into a database tree. The caller
supplies a trust file whose entries name an external manifest path and the
SHA-256 of that manifest's exact bytes. A missing entry fails closed.

Container model
---------------
The lock describes *registry manifest identity* and the declared execution
platform. It cannot prove which bytes an engine has cached locally, and a
submit-host gate cannot certify heterogeneous remote workers. The report states
those limits explicitly instead of implying runtime image identity was proven.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

import yaml

REPORT_SCHEMA_ID = "archeaflow-reproducibility-preflight"
REPORT_SCHEMA_VERSION = 1
TRUST_SCHEMA_ID = "archeaflow-database-trust"
TRUST_SCHEMA_VERSION = 1
ENGINE_CHOICES = ("docker", "singularity", "apptainer")
_HEX64 = re.compile(r"^[0-9a-f]{64}$")


class PreflightError(RuntimeError):
    """A preflight requirement was not met; the run must not start children."""


# ---------------------------------------------------------------------------
# Tool loading
# ---------------------------------------------------------------------------


def load_tool(path: Path, module_name: str):
    """Load an existing standalone tool without modifying the caller's tree."""
    path = Path(path).expanduser().resolve()
    if not path.is_file():
        raise PreflightError(f"preflight tool not found: {path}")
    spec = importlib.util.spec_from_file_location(module_name, path)
    if spec is None or spec.loader is None:
        raise PreflightError(f"cannot load preflight tool: {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


# ---------------------------------------------------------------------------
# Trust file and requirements
# ---------------------------------------------------------------------------


def _read_yaml(path: Path) -> Any:
    try:
        return yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    except OSError as exc:
        raise PreflightError(f"cannot read {path}: {exc}") from exc
    except yaml.YAMLError as exc:
        raise PreflightError(f"invalid YAML in {path}: {exc}") from exc


def load_requirements(path: Path) -> List[Dict[str, str]]:
    """Read the JSON list the parent workflow built from enabled stages."""
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except OSError as exc:
        raise PreflightError(f"cannot read database requirements: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise PreflightError(f"invalid database requirements JSON: {exc}") from exc

    if not isinstance(raw, list):
        raise PreflightError("database requirements must be a JSON list")
    requirements: List[Dict[str, str]] = []
    seen = set()
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            raise PreflightError(f"database requirement {index} is not an object")
        resource_id = item.get("resource_id")
        database_path = item.get("path")
        if not isinstance(resource_id, str) or not resource_id.strip():
            raise PreflightError(f"database requirement {index} has no resource_id")
        if not isinstance(database_path, str) or not database_path.strip():
            raise PreflightError(
                f"database requirement {resource_id} has no database path"
            )
        if resource_id in seen:
            raise PreflightError(f"duplicate database requirement: {resource_id}")
        seen.add(resource_id)
        requirements.append(
            {"resource_id": resource_id.strip(), "path": database_path.strip()}
        )
    return requirements


def load_trust(path: Path) -> Dict[str, Dict[str, Any]]:
    document = _read_yaml(path)
    if not isinstance(document, dict):
        raise PreflightError(f"{path} is not a YAML mapping")
    schema = document.get("schema")
    if not isinstance(schema, dict):
        raise PreflightError(f"{path} has no schema mapping")
    if schema.get("id") != TRUST_SCHEMA_ID:
        raise PreflightError(
            f"{path} schema id is {schema.get('id')!r}, expected {TRUST_SCHEMA_ID!r}"
        )
    if schema.get("version") != TRUST_SCHEMA_VERSION:
        raise PreflightError(
            f"{path} schema version is {schema.get('version')!r}, "
            f"expected {TRUST_SCHEMA_VERSION}"
        )
    anchors = document.get("trust_anchors")
    if not isinstance(anchors, dict):
        raise PreflightError(f"{path} has no trust_anchors mapping")
    return anchors


def _normalise_digest(value: Any) -> Optional[str]:
    if not isinstance(value, str):
        return None
    text = value.strip().lower()
    if text.startswith("sha256:"):
        text = text[len("sha256:") :]
    return text if _HEX64.fullmatch(text) else None


def _is_inside(path: Path, parent: Path) -> bool:
    try:
        path.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def _anchor_for(
    requirement: Dict[str, str],
    anchors: Dict[str, Any],
    trust_path: Path,
) -> Tuple[Dict[str, Any], Path, str]:
    """Validate the cheap parts of one trust entry before any file is hashed."""
    resource_id = requirement["resource_id"]
    anchor = anchors.get(resource_id)
    if not isinstance(anchor, dict):
        raise PreflightError(
            f"{resource_id}: no trust anchor. Refusing to treat an R18 "
            "fingerprint or an unauthenticated manifest as a baseline. Enroll "
            "the database with 'database_manifest.py record --deep' and place "
            "its manifest digest in the external trust file."
        )

    database_path = Path(requirement["path"]).expanduser()
    if not database_path.is_dir():
        raise PreflightError(
            f"{resource_id}: database path is not a directory: {database_path}. "
            "Deep manifest verification only supports directory databases."
        )

    manifest_value = anchor.get("manifest_path")
    if not isinstance(manifest_value, str) or not manifest_value.strip():
        raise PreflightError(f"{resource_id}: trust anchor has no manifest_path")
    manifest_path = Path(manifest_value).expanduser()
    if not manifest_path.is_file():
        raise PreflightError(
            f"{resource_id}: manifest file does not exist: {manifest_path}"
        )

    expected = _normalise_digest(anchor.get("manifest_sha256"))
    if expected is None:
        raise PreflightError(
            f"{resource_id}: trust anchor manifest_sha256 is missing or not a "
            "SHA-256 digest"
        )

    if _is_inside(trust_path, database_path):
        raise PreflightError(
            f"{resource_id}: trust file {trust_path} is inside the database "
            "tree; the sole trust anchor must live outside it"
        )
    if _is_inside(manifest_path, database_path):
        raise PreflightError(
            f"{resource_id}: manifest {manifest_path} is inside the database "
            "tree; the manifest and its digest must live outside it"
        )

    recorded_database = anchor.get("database_path")
    if recorded_database is not None:
        if not isinstance(recorded_database, str) or not recorded_database.strip():
            raise PreflightError(
                f"{resource_id}: trust anchor database_path must be a path or null"
            )
        if os.path.realpath(recorded_database) != os.path.realpath(database_path):
            raise PreflightError(
                f"{resource_id}: trust anchor is bound to {recorded_database!r}, "
                f"but this run uses {str(database_path)!r}"
            )

    return anchor, manifest_path, expected


# ---------------------------------------------------------------------------
# Database verification
# ---------------------------------------------------------------------------


def verify_database(
    requirement: Dict[str, str],
    manifest_path: Path,
    expected_manifest_sha256: str,
    database_manifest_module,
) -> Dict[str, Any]:
    """Verify one database deeply against an authenticated, enrolled manifest."""
    resource_id = requirement["resource_id"]
    database_path = Path(requirement["path"]).expanduser()

    try:
        raw = manifest_path.read_bytes()
        manifest = json.loads(raw)
    except OSError as exc:
        raise PreflightError(f"{resource_id}: cannot read manifest: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise PreflightError(f"{resource_id}: invalid manifest JSON: {exc}") from exc

    if not isinstance(manifest, dict):
        raise PreflightError(f"{resource_id}: manifest is not a JSON object")
    if manifest.get("deep") is not True:
        raise PreflightError(
            f"{resource_id}: enrolled manifest was not recorded with --deep; "
            "a shallow baseline cannot support CONTENT_VERIFIED"
        )
    for entry in manifest.get("files", []):
        if not isinstance(entry, dict) or "sha256" not in entry:
            raise PreflightError(
                f"{resource_id}: enrolled manifest has file entries without "
                "content digests; re-enroll with 'database_manifest.py record "
                "--deep'"
            )

    actual_manifest_sha256 = database_manifest_module.sha256_file(manifest_path)
    result = database_manifest_module.verify_manifest(
        database_path,
        manifest,
        deep=True,
        expected_manifest_sha256=expected_manifest_sha256,
        manifest_sha256=actual_manifest_sha256,
        require_integrity=True,
        exclude_paths=[manifest_path],
    )

    status = result.get("status")
    authenticated = result.get("manifest_authenticated")
    if (
        status != database_manifest_module.CONTENT_VERIFIED
        or authenticated != "AUTHENTICATED"
        or result.get("content_verified") is not True
    ):
        detail: List[str] = []
        for key in ("invalid_reasons", "errors", "content_changed", "added", "removed"):
            values = result.get(key)
            if values:
                detail.append(f"{key}={values}")
        suffix = "; " + "; ".join(detail) if detail else ""
        raise PreflightError(
            f"{resource_id}: deep verification failed with status {status!r} "
            f"(manifest_authenticated={authenticated!r}); CONTENT_VERIFIED was "
            f"required{suffix}"
        )

    return {
        "resource_id": resource_id,
        "path": str(database_path),
        "status": status,
        "manifest_path": str(manifest_path),
        "manifest_sha256": actual_manifest_sha256,
        "expected_manifest_sha256": expected_manifest_sha256,
        "manifest_authenticated": authenticated,
        "content_verified": True,
        "deep": True,
        "require_integrity": True,
        "fingerprint": result.get("fingerprint_current"),
        "file_count": manifest.get("file_count"),
        "total_bytes": manifest.get("total_bytes"),
        "files_read": len(result.get("files_read", [])),
    }


# ---------------------------------------------------------------------------
# Container lock validation and host gate
# ---------------------------------------------------------------------------


def check_container_lock(
    lock_path: Path,
    contract_path: Path,
    engine: str,
    pin_module,
) -> Dict[str, Any]:
    """Offline structural validation plus the engine-aware host gate."""
    engine = (engine or "").strip().lower()
    if engine not in ENGINE_CHOICES:
        raise PreflightError(
            "container engine is unknown; expected one of "
            f"{', '.join(ENGINE_CHOICES)}"
        )

    contract = _read_yaml(contract_path)
    lock = _read_yaml(lock_path)
    if not isinstance(contract, dict):
        raise PreflightError(f"{contract_path} is not a YAML mapping")
    if not isinstance(lock, dict):
        raise PreflightError(f"{lock_path} is not a YAML mapping")

    try:
        problems = pin_module.validate_lock(contract, lock)
    except Exception as exc:
        raise PreflightError(
            f"container lock structural validation failed: {exc}"
        ) from exc
    if problems:
        raise PreflightError(
            "container lock structural validation failed: " + "; ".join(problems)
        )

    try:
        host = pin_module.detect_host_platform(engine)
    except Exception as exc:  # HostPlatformError and any runner failure
        raise PreflightError(f"container host platform check failed: {exc}") from exc

    try:
        problems = pin_module.check_host_compatibility(lock, host)
    except Exception as exc:
        raise PreflightError(
            f"container host compatibility check failed: {exc}"
        ) from exc
    if problems:
        raise PreflightError(
            "container host compatibility check failed: " + "; ".join(problems)
        )

    schema = lock.get("schema", {})
    return {
        "lock_path": str(lock_path),
        "contract_path": str(contract_path),
        "structural_validation": "PASS",
        "host_compatibility": "PASS",
        "engine": engine,
        "host_platform": host,
        "pin_count": len(lock.get("pins", [])),
        "platform_model": schema.get("platform_model"),
        "supported_platforms": schema.get("supported_platforms", []),
        "registry_access": "NONE",
        "registry_tag_drift_checked": False,
        "runtime_image_identity_proven": False,
        "submit_host_only": True,
    }


# ---------------------------------------------------------------------------
# Orchestration
# ---------------------------------------------------------------------------


def _write_report(report: Dict[str, Any], destination: Path) -> None:
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(
        prefix=destination.name + ".", suffix=".tmp", dir=str(destination.parent)
    )
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(report, handle, indent=2, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, destination)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def run_preflight(
    *,
    report_path: Path,
    container_lock: Path,
    container_contract: Path,
    engine: str,
    trust_path: Path,
    requirements_path: Path,
    database_manifest_module=None,
    pin_module=None,
) -> Tuple[Optional[Dict[str, Any]], List[str]]:
    """Run every check. Return a report only when nothing failed."""
    report_path = Path(report_path)
    # A stale success receipt must never survive a failed run.
    if report_path.exists():
        report_path.unlink()

    errors: List[str] = []
    try:
        requirements = load_requirements(requirements_path)
    except PreflightError as exc:
        return None, [str(exc)]
    try:
        anchors = load_trust(trust_path)
    except PreflightError as exc:
        return None, [str(exc)]

    # Cheap trust checks first: no database is read until every anchor is usable.
    validated: List[Tuple[Dict[str, str], Dict[str, Any], Path, str]] = []
    for requirement in requirements:
        try:
            anchor, manifest_path, expected = _anchor_for(
                requirement, anchors, trust_path
            )
            validated.append((requirement, anchor, manifest_path, expected))
        except PreflightError as exc:
            errors.append(str(exc))
    if errors:
        return None, errors

    try:
        database_manifest_module = database_manifest_module or load_tool(
            Path(__file__).resolve().parent / "database_manifest.py",
            "archeaflow_database_manifest_preflight",
        )
    except PreflightError as exc:
        return None, [str(exc)]
    try:
        pin_module = pin_module or load_tool(
            Path(__file__).resolve().parent / "pin_container_images.py",
            "archeaflow_pin_container_images_preflight",
        )
    except PreflightError as exc:
        return None, [str(exc)]

    try:
        container = check_container_lock(
            container_lock, container_contract, engine, pin_module
        )
    except PreflightError as exc:
        return None, [str(exc)]

    databases: List[Dict[str, Any]] = []
    for requirement, _anchor, manifest_path, expected in validated:
        try:
            databases.append(
                verify_database(
                    requirement,
                    manifest_path,
                    expected,
                    database_manifest_module,
                )
            )
        except PreflightError as exc:
            errors.append(str(exc))
    if errors:
        return None, errors

    report = {
        "schema": {
            "id": REPORT_SCHEMA_ID,
            "version": REPORT_SCHEMA_VERSION,
            "stage": "7C.2-C",
        },
        "status": "PASS",
        "checked_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "container_lock": container,
        "database_integrity": {
            "trust_file": str(trust_path),
            "verification": "DEEP_AUTHENTICATED_MANIFEST",
            "require_integrity": True,
            "required_status": "CONTENT_VERIFIED",
            "databases": databases,
        },
        "limits": [
            "A submit-host platform check cannot certify heterogeneous remote "
            "compute nodes; the same gate must run on those nodes.",
            "A pinned manifest digest proves registry identity, not which bytes "
            "an engine has cached locally. Runtime image identity is not proven.",
            "Registry tag drift is not checked during ordinary startup.",
            "Child-pipeline-internal databases and image declarations remain "
            "owned by those child pipelines.",
        ],
    }
    _write_report(report, report_path)
    return report, []


def main(argv: Optional[Iterable[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--report", required=True)
    parser.add_argument("--container-lock", required=True)
    parser.add_argument("--container-contract", required=True)
    parser.add_argument("--engine", required=True, choices=ENGINE_CHOICES)
    parser.add_argument("--database-trust", required=True)
    parser.add_argument("--database-requirements", required=True)
    args = parser.parse_args(list(argv) if argv is not None else None)

    report, errors = run_preflight(
        report_path=Path(args.report),
        container_lock=Path(args.container_lock),
        container_contract=Path(args.container_contract),
        engine=args.engine,
        trust_path=Path(args.database_trust),
        requirements_path=Path(args.database_requirements),
    )
    if errors:
        for error in errors:
            print(f"ERROR: {error}", file=sys.stderr)
        print(
            "ERROR: reproducibility preflight failed; no child pipeline may start.",
            file=sys.stderr,
        )
        return 1

    databases = report["database_integrity"]["databases"]
    container = report["container_lock"]
    print(
        json.dumps(
            {
                "status": "PASS",
                "report": args.report,
                "container_pins": container["pin_count"],
                "engine": container["engine"],
                "host_platform": container["host_platform"],
                "databases_verified": [item["resource_id"] for item in databases],
            },
            indent=2,
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
