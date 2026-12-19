#!/usr/bin/env python3
"""
pin_container_images.py — resolve parent container tags to immutable digests.

Stage 7C.1 recorded every ArcheaFlow-owned container as a mutable tag. A tag
is a name, not an identity: the same tag can point at different bytes later.
This tool resolves each *unique* parent Docker reference to the registry
manifest digest and records an engine-appropriate pinned reference:

    Docker                 repo@sha256:<digest>
    Singularity/Apptainer  docker://repo@sha256:<digest>

Both engines then pull the exact manifest the digest names. No image layers
are pulled here; only the manifest, its config metadata and its digest are read
from the registry.

The digest is verified, not merely reported: the raw manifest bytes are
fetched and SHA-256 hashed, and the result must equal the digest the registry
reports. A mismatch fails the resolution.

Platform model (Stage 7C.2-B)
-----------------------------
Each pin is a *single-platform image manifest digest*, not a multi-arch index
digest. That is deliberate: an index digest lets the engine select a variant,
while a manifest digest names one configuration and layer set. Because the
choice is single-platform, the execution platform must be recorded explicitly
so a non-matching host is rejected instead of silently emulated or failing at
exec time.

Per pin the lock records::

    platform:
      os: linux
      architecture: amd64
      variant: null
    platform_source: REGISTRY_CONFIG_VIA_IMAGETOOLS

`--check-host` compares those fields against the platform of the engine
Nextflow will actually use. The engine must be named explicitly:

    --engine docker        Docker Engine server Os/Arch
    --engine singularity   execution host Os/Arch
    --engine apptainer     execution host Os/Arch

An unspecified or unknown engine fails closed. Docker is not consulted for
Singularity/Apptainer merely because a daemon is reachable, and an unavailable
Docker Engine is an error rather than a silent fall-back to the host. A
submit-host check cannot prove the architecture of heterogeneous remote compute
nodes unless the same check is run on those nodes.

Lock hardening (Stage 7C.2-B)
-----------------------------
- media types are allowlisted; an index digest is rejected by this model;
- duplicate pin references and duplicate digests are rejected;
- the original mutable tag is required provenance, so tag drift cannot be
  masked by a pinned reference;
- the lock is written through a temp file and atomically replaced;
- `--check` compares digest, media type, digest kind, platform and the engine
  reference forms, not just the digest.

Modes
-----
    pin_container_images.py --resolve      resolve every parent reference and
                                            write conf/container_pins.yml
    pin_container_images.py --check        re-resolve and fail on any drift;
                                            requires --engine for the host gate
    pin_container_images.py --check-host   offline host-platform gate; requires
                                            --engine docker|singularity|apptainer
    pin_container_images.py               offline validation of the lock against
                                            the contract (no network)

The offline modes never contact a registry. `--check` re-resolves tags, so it
does contact a registry; it also requires --engine for the host gate.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform as host_platform
import re
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

import yaml

REPO = Path(__file__).resolve().parents[1]
CONTRACT_PATH = REPO / "conf" / "resource_identity.yml"
LOCK_PATH = REPO / "conf" / "container_pins.yml"

DIGEST_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
TOOL = "docker"
TOOL_SUBCOMMAND = ["buildx", "imagetools", "inspect"]

LOCK_SCHEMA_VERSION = 2
PLATFORM_MODEL = "SINGLE_PLATFORM_MANIFEST_DIGEST"

# Only single-platform manifest media types are valid for this pin model.
MANIFEST_MEDIA_TYPES = {
    "application/vnd.docker.distribution.manifest.v2+json",
    "application/vnd.oci.image.manifest.v1+json",
}
# Recognised but explicitly not supported by the single-platform model.
INDEX_MEDIA_TYPES = {
    "application/vnd.docker.distribution.manifest.list.v2+json",
    "application/vnd.oci.image.index.v1+json",
}
PLATFORM_SOURCES = {
    "REGISTRY_CONFIG_VIA_IMAGETOOLS",
    "LOCAL_DOCKER_IMAGE_CONFIG_REPO_DIGEST_MATCHED",
    "REGISTRY_CONFIG_BLOB_READ_ONLY",
}

ARCH_ALIASES = {
    "x86_64": "amd64",
    "x86-64": "amd64",
    "amd64": "amd64",
    "aarch64": "arm64",
    "arm64": "arm64",
    "armv7l": "arm",
    "i386": "386",
    "i686": "386",
}


class ResolveError(RuntimeError):
    pass


class HostPlatformError(RuntimeError):
    """The selected engine's execution platform could not be established."""


def strip_tag(reference: str) -> str:
    """Return *reference* without its tag, preserving registry ports.

    ``quay.io/biocontainers/python:3.10`` -> ``quay.io/biocontainers/python``
    ``registry.example:5000/team/tool``    -> unchanged (no tag)
    """
    if "@sha256:" in reference:
        return reference.split("@", 1)[0]
    head, sep, tail = reference.rpartition(":")
    if sep and "/" not in tail:
        return head
    return reference


def strip_scheme(reference: str) -> str:
    for prefix in ("docker://", "oras://", "https://", "http://"):
        if reference.startswith(prefix):
            return reference[len(prefix):]
    return reference


def pinned_docker_reference(reference: str, digest: str) -> str:
    return f"{strip_tag(strip_scheme(reference))}@{digest}"


def pinned_singularity_reference(reference: str, digest: str) -> str:
    return f"docker://{pinned_docker_reference(reference, digest)}"


def _run_text(command: List[str]) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(command, capture_output=True, text=True, timeout=180)
    except FileNotFoundError as exc:
        raise ResolveError(
            f"{command[0]!r} is not installed or not on PATH"
        ) from exc
    except subprocess.TimeoutExpired as exc:
        raise ResolveError(
            f"command timed out after {exc.timeout}s: {' '.join(command)}"
        ) from exc


def _run_bytes(command: List[str]) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(command, capture_output=True, timeout=180)
    except FileNotFoundError as exc:
        raise ResolveError(
            f"{command[0]!r} is not installed or not on PATH"
        ) from exc
    except subprocess.TimeoutExpired as exc:
        raise ResolveError(
            f"command timed out after {exc.timeout}s: {' '.join(command)}"
        ) from exc


def parse_inspect_output(text: str) -> Dict[str, str]:
    """Extract Name/MediaType/Digest from ``imagetools inspect`` output."""
    fields: Dict[str, str] = {}
    for line in text.splitlines():
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        key = key.strip()
        if key in {"Name", "MediaType", "Digest"}:
            fields[key] = value.strip()
    return fields


def digest_kind(media_type: str) -> str:
    media_type = (media_type or "").lower()
    if "manifest.list" in media_type or "image.index" in media_type:
        return "manifest_list"
    return "manifest"


def parse_platform_json(text: str) -> Dict[str, Any]:
    """Extract os/architecture/variant from ``imagetools inspect --format``.

    The JSON document returned by ``docker buildx imagetools inspect --format
    '{{json .}}'`` carries the image config under ``image``. A multi-arch index
    has no single config there, so this model rejects it rather than guessing.
    """
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ResolveError(f"cannot parse platform metadata as JSON: {exc}") from exc

    image = data.get("image")
    if not isinstance(image, dict):
        raise ResolveError(
            "registry returned no single-platform image config; a multi-arch "
            "index is not supported by the single-platform pin model"
        )
    os_name = image.get("os")
    architecture = image.get("architecture")
    if not os_name or not architecture:
        raise ResolveError(
            "registry platform metadata is missing os or architecture"
        )
    return {
        "os": str(os_name).lower(),
        "architecture": str(architecture).lower(),
        "variant": image.get("variant") or None,
    }


def resolve_platform(
    reference: str,
    runner: Optional[Callable[[List[str]], subprocess.CompletedProcess]] = None,
) -> Dict[str, Any]:
    """Read a reference's single-platform os/architecture/variant."""
    runner = runner or _run_text
    proc = runner(
        [TOOL, *TOOL_SUBCOMMAND, "--format", "{{json .}}", reference]
    )
    if proc.returncode != 0:
        raise ResolveError(
            f"cannot read platform metadata for {reference!r}: "
            f"{proc.stderr.strip() or proc.stdout.strip()}"
        )
    return parse_platform_json(proc.stdout)


def resolve_reference(
    reference: str,
    runner: Optional[Callable[[List[str]], subprocess.CompletedProcess]] = None,
    raw_runner: Optional[Callable[[List[str]], subprocess.CompletedProcess]] = None,
    platform_runner: Optional[
        Callable[[List[str]], subprocess.CompletedProcess]
    ] = None,
) -> Dict[str, Any]:
    """Resolve one reference through the registry and verify its digest.

    ``runner``, ``raw_runner`` and ``platform_runner`` are injectable so tests
    can exercise this without network access.
    """
    runner = runner or _run_text
    raw_runner = raw_runner or _run_bytes
    platform_runner = platform_runner or runner

    inspect = runner([TOOL, *TOOL_SUBCOMMAND, reference])
    if inspect.returncode != 0:
        raise ResolveError(
            f"cannot inspect {reference!r}: {inspect.stderr.strip() or inspect.stdout.strip()}"
        )

    fields = parse_inspect_output(inspect.stdout)
    digest = fields.get("Digest", "")
    media_type = fields.get("MediaType", "")
    if not DIGEST_RE.fullmatch(digest):
        raise ResolveError(f"{reference!r}: registry returned no valid digest ({digest!r})")

    if media_type in INDEX_MEDIA_TYPES or digest_kind(media_type) == "manifest_list":
        raise ResolveError(
            f"{reference!r}: resolves to a multi-arch index ({media_type}); "
            "this tool pins single-platform manifest digests"
        )
    if media_type not in MANIFEST_MEDIA_TYPES:
        raise ResolveError(
            f"{reference!r}: unsupported media type {media_type!r}; "
            f"allowed: {sorted(MANIFEST_MEDIA_TYPES)}"
        )

    raw = raw_runner([TOOL, *TOOL_SUBCOMMAND, "--raw", reference])
    if raw.returncode != 0:
        raise ResolveError(
            f"cannot read raw manifest for {reference!r}: "
            f"{raw.stderr.decode(errors='replace').strip()}"
        )
    raw_bytes = raw.stdout if isinstance(raw.stdout, bytes) else raw.stdout.encode()
    actual = "sha256:" + hashlib.sha256(raw_bytes).hexdigest()
    if actual != digest:
        raise ResolveError(
            f"{reference!r}: digest mismatch: registry reported {digest}, "
            f"raw manifest hashes to {actual}"
        )

    platform_info = resolve_platform(reference, platform_runner)

    return {
        "declared_reference": reference,
        "resolved_digest": digest,
        "digest_kind": digest_kind(media_type),
        "media_type": media_type,
        "platform": platform_info,
        "platform_source": "REGISTRY_CONFIG_VIA_IMAGETOOLS",
        "pinned_docker": pinned_docker_reference(reference, digest),
        "pinned_singularity": pinned_singularity_reference(reference, digest),
        "verified": True,
        "verification": "sha256(raw_manifest_bytes) == registry_digest",
        "layers_pulled": False,
    }


def load_contract(path: Path = CONTRACT_PATH) -> Dict[str, Any]:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def declared_docker_reference(item: Dict[str, Any]) -> str:
    """Return the mutable Docker reference a pin was resolved from.

    After 7C.2 the contract's ``declared_reference`` holds the pinned digest
    while ``original_tag_reference`` preserves the tag that was resolved.
    Prefer the original tag; fall back to ``declared_reference`` for contracts
    that have not yet been pinned. ``contract_provenance_problems()`` rejects
    the fallback when the declared reference is itself a digest.
    """
    original = item.get("original_tag_reference") or {}
    return original.get("docker") or item["declared_reference"]["docker"]


def contract_provenance_problems(contract: Dict[str, Any]) -> List[str]:
    """Reject a contract that cannot distinguish a tag from a pinned digest."""
    problems: List[str] = []
    for item in contract.get("parent", {}).get("containers", []):
        resource_id = item.get("resource_id", "?")
        original = (item.get("original_tag_reference") or {}).get("docker")
        declared = (item.get("declared_reference") or {}).get("docker")
        if not original:
            problems.append(
                f"{resource_id}: original_tag_reference.docker is missing; "
                "tag drift cannot be detected"
            )
        elif declared and original == declared:
            problems.append(
                f"{resource_id}: original_tag_reference.docker equals the "
                "pinned reference; tag drift would be invisible"
            )
    return problems


def unique_parent_references(contract: Dict[str, Any]) -> List[Tuple[str, List[str]]]:
    """Return (docker reference, resource_ids) sorted by reference."""
    grouped: Dict[str, List[str]] = {}
    for item in contract["parent"]["containers"]:
        reference = declared_docker_reference(item)
        grouped.setdefault(reference, []).append(item["resource_id"])
    return sorted(grouped.items())


def _platform_label(platform_info: Dict[str, Any]) -> str:
    label = f"{platform_info.get('os')}/{platform_info.get('architecture')}"
    if platform_info.get("variant"):
        label += f"/{platform_info['variant']}"
    return label


def build_lock(
    contract: Dict[str, Any],
    resolver=resolve_reference,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    pins = []
    for reference, resource_ids in unique_parent_references(contract):
        pin = resolver(reference)
        pin["resource_ids"] = sorted(resource_ids)
        pins.append(pin)

    timestamp = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    resolved_at = timestamp.replace(microsecond=0).isoformat()
    supported = sorted(
        {_platform_label(pin["platform"]) for pin in pins if pin.get("platform")}
    )

    return {
        "schema": {
            "id": "archeaflow-container-pins",
            "version": LOCK_SCHEMA_VERSION,
            "stage": "7C.2",
            "generated_on": resolved_at[:10],
            "resolved_at": resolved_at,
            "resolution_timestamp_precision": "SECOND",
            "platform_recorded_at": resolved_at,
            "generation_tool": "bin/pin_container_images.py",
            "resolution_method": "docker buildx imagetools inspect",
            "verification": "sha256(raw_manifest_bytes) == registry_digest",
            "layers_pulled": False,
            "platform_model": PLATFORM_MODEL,
            "platform_evidence": (
                "per-image config os/architecture/variant read via "
                "docker buildx imagetools inspect --format"
            ),
            "supported_platforms": supported,
            "media_type_allowlist": sorted(MANIFEST_MEDIA_TYPES),
        },
        "pins": pins,
    }


def write_lock(lock: Dict[str, Any], path: Path = LOCK_PATH) -> None:
    """Write the lock atomically so a crash cannot leave a truncated file."""
    text = yaml.safe_dump(lock, sort_keys=False, default_flow_style=False)
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(
        dir=str(path.parent), prefix=f".{path.name}.", suffix=".tmp"
    )
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def validate_lock(contract: Dict[str, Any], lock: Dict[str, Any]) -> List[str]:
    """Offline structural validation. Returns a list of problems."""
    problems: List[str] = []
    if not isinstance(lock, dict):
        return ["lock is not a mapping"]

    schema = lock.get("schema")
    if not isinstance(schema, dict):
        problems.append("lock has no schema mapping")
    else:
        if schema.get("version") != LOCK_SCHEMA_VERSION:
            problems.append(
                f"schema version is {schema.get('version')!r}, "
                f"expected {LOCK_SCHEMA_VERSION}"
            )
        if schema.get("platform_model") != PLATFORM_MODEL:
            problems.append(
                f"platform_model is {schema.get('platform_model')!r}, "
                f"expected {PLATFORM_MODEL!r}"
            )
        if schema.get("layers_pulled") is not False:
            problems.append("schema layers_pulled must be false")

    pins = lock.get("pins")
    if not isinstance(pins, list):
        return problems + ["lock has no pins list"]

    problems.extend(contract_provenance_problems(contract))

    expected = dict(unique_parent_references(contract))
    actual: Dict[str, Dict[str, Any]] = {}
    duplicate_references: List[str] = []
    for pin in pins:
        reference = pin.get("declared_reference")
        if reference in actual:
            duplicate_references.append(reference)
        actual[reference] = pin
    if duplicate_references:
        problems.append(f"duplicate pin references: {sorted(duplicate_references)}")

    if set(actual) != set(expected):
        missing = sorted(set(expected) - set(actual))
        extra = sorted(set(actual) - set(expected))
        if missing:
            problems.append(f"missing pins: {missing}")
        if extra:
            problems.append(f"unexpected pins: {extra}")

    seen_digests: Dict[str, str] = {}
    for pin in pins:
        reference = pin.get("declared_reference")
        digest = pin.get("resolved_digest", "")
        if not DIGEST_RE.fullmatch(digest):
            problems.append(f"{reference}: invalid digest {digest!r}")
            continue
        if digest in seen_digests:
            problems.append(
                f"{reference}: duplicate digest shared with {seen_digests[digest]}"
            )
        seen_digests[digest] = reference

        if pin.get("verified") is not True:
            problems.append(f"{reference}: not marked verified")
        if pin.get("layers_pulled") is not False:
            problems.append(f"{reference}: layers_pulled must be false")
        if pin.get("pinned_docker") != pinned_docker_reference(reference, digest):
            problems.append(f"{reference}: pinned_docker does not match digest")
        if pin.get("pinned_singularity") != pinned_singularity_reference(reference, digest):
            problems.append(f"{reference}: pinned_singularity does not match digest")

        media_type = pin.get("media_type")
        if media_type not in MANIFEST_MEDIA_TYPES:
            problems.append(
                f"{reference}: disallowed media type {media_type!r}; "
                f"allowed: {sorted(MANIFEST_MEDIA_TYPES)}"
            )
        if pin.get("digest_kind") != "manifest":
            problems.append(
                f"{reference}: digest_kind must be 'manifest' for the "
                "single-platform pin model"
            )

        platform_info = pin.get("platform")
        if not isinstance(platform_info, dict):
            problems.append(f"{reference}: platform metadata is missing")
        else:
            os_name = platform_info.get("os")
            architecture = platform_info.get("architecture")
            if not os_name:
                problems.append(f"{reference}: platform.os is missing")
            if not architecture:
                problems.append(f"{reference}: platform.architecture is missing")
            variant = platform_info.get("variant")
            if variant is not None and not isinstance(variant, str):
                problems.append(f"{reference}: platform.variant must be a string or null")

        if pin.get("platform_source") not in PLATFORM_SOURCES:
            problems.append(
                f"{reference}: unknown platform_source {pin.get('platform_source')!r}"
            )

    # The lock is keyed by unique reference; every resource_id must be covered.
    covered = {rid for pin in pins for rid in pin.get("resource_ids", [])}
    expected_ids = {
        item["resource_id"] for item in contract["parent"]["containers"]
    }
    if covered != expected_ids:
        problems.append(
            f"resource_id coverage differs: missing {sorted(expected_ids - covered)}, "
            f"extra {sorted(covered - expected_ids)}"
        )

    if isinstance(schema, dict):
        recorded_supported = sorted(
            {
                _platform_label(pin["platform"])
                for pin in pins
                if isinstance(pin.get("platform"), dict)
                and pin["platform"].get("os")
                and pin["platform"].get("architecture")
            }
        )
        if schema.get("supported_platforms") != recorded_supported:
            problems.append(
                f"schema supported_platforms {schema.get('supported_platforms')!r} "
                f"does not match the pins {recorded_supported!r}"
            )
        if schema.get("media_type_allowlist") != sorted(MANIFEST_MEDIA_TYPES):
            problems.append(
                "schema media_type_allowlist does not match the allowed "
                "manifest media types"
            )
    return problems


def check_against_registry(
    lock: Dict[str, Any], resolver=resolve_reference
) -> List[str]:
    """Re-resolve every pinned reference and report any drift.

    Compares the full identity the lock records, not only the digest, so a
    republished tag that keeps a digest but changes media type or platform is
    still reported.
    """
    problems: List[str] = []
    compared = (
        "resolved_digest",
        "pinned_docker",
        "pinned_singularity",
        "media_type",
        "digest_kind",
        "platform",
    )
    for pin in lock["pins"]:
        reference = pin["declared_reference"]
        try:
            current = resolver(reference)
        except ResolveError as exc:
            problems.append(str(exc))
            continue
        for key in compared:
            if current.get(key) != pin.get(key):
                problems.append(
                    f"{reference}: {key} drifted: lock has {pin.get(key)!r}, "
                    f"registry reports {current.get(key)!r}"
                )
    return problems


def normalise_architecture(value: Optional[str]) -> str:
    value = (value or "").lower()
    return ARCH_ALIASES.get(value, value)


def _host_uname() -> Tuple[str, str]:
    return host_platform.system(), host_platform.machine()


def detect_host_platform(
    engine: Optional[str],
    runner: Optional[Callable[[List[str]], subprocess.CompletedProcess]] = None,
    host_reader: Optional[Callable[[], Tuple[str, str]]] = None,
) -> Dict[str, Any]:
    """Return the execution platform of the engine Nextflow will use.

    Docker runs containers in its own engine, so ``--engine docker`` reads the
    Docker Engine's server ``Os``/``Arch``. Singularity and Apptainer execute
    directly on the host, so they read the host uname instead. Docker is never
    consulted for Singularity/Apptainer merely because a daemon is reachable.

    The engine must be known. An unspecified or unrecognised engine fails
    closed rather than guessing, and an unavailable Docker Engine is an error
    rather than a silent fall-back to the host platform.

    This checks the *submit* host only. It cannot prove the architecture of
    heterogeneous remote compute nodes; the same check must run on those nodes.
    """
    engine = (engine or "").strip().lower()

    if engine == "docker":
        runner = runner or _run_text
        try:
            proc = runner(
                [TOOL, "version", "--format", "{{.Server.Os}}/{{.Server.Arch}}"]
            )
        except ResolveError as exc:
            raise HostPlatformError(
                "selected engine is docker but the Docker Engine platform could "
                f"not be read: {exc}. Start Docker, or select the engine "
                "Nextflow actually uses (--engine singularity|apptainer)."
            ) from exc
        if proc.returncode != 0:
            detail = proc.stderr.strip() or proc.stdout.strip() or "no output"
            raise HostPlatformError(
                "selected engine is docker but 'docker version' failed: "
                f"{detail}. Start the Docker daemon, or select the engine "
                "Nextflow actually uses."
            )
        text = proc.stdout.strip()
        if "/" not in text:
            raise HostPlatformError(
                "selected engine is docker but Docker returned no Os/Arch "
                f"platform ({text!r})."
            )
        os_name, architecture = text.split("/", 1)
        return {
            "os": os_name.lower(),
            "architecture": normalise_architecture(architecture),
            "variant": None,
            "source": "DOCKER_ENGINE",
        }

    if engine in {"singularity", "apptainer"}:
        host_reader = host_reader or _host_uname
        os_name, architecture = host_reader()
        return {
            "os": str(os_name).lower(),
            "architecture": normalise_architecture(architecture),
            "variant": None,
            "source": "EXECUTION_HOST",
        }

    raise HostPlatformError(
        "selected container engine is unknown; pass --engine docker, "
        "--engine singularity or --engine apptainer. Refusing to guess, "
        "because host checks must use the engine Nextflow actually runs."
    )


def check_host_compatibility(
    lock: Dict[str, Any], host: Optional[Dict[str, Any]]
) -> List[str]:
    """Report pins whose recorded platform is not the execution platform."""
    if not host:
        return ["execution platform is unknown; engine selection is unresolved"]
    host_arch = normalise_architecture(host.get("architecture"))
    host_variant = host.get("variant")
    problems: List[str] = []

    required: Dict[Tuple[str, str, Optional[str]], List[str]] = {}
    for pin in lock.get("pins", []):
        reference = pin.get("declared_reference", "?")
        info = pin.get("platform") or {}
        os_name = info.get("os")
        architecture = normalise_architecture(info.get("architecture"))
        variant = info.get("variant")
        if not os_name or not architecture:
            problems.append(f"{reference}: platform is not recorded")
            continue
        required.setdefault((os_name, architecture, variant), []).append(reference)

    for (os_name, architecture, variant), references in sorted(required.items()):
        label = f"{os_name}/{architecture}" + (f"/{variant}" if variant else "")
        example = references[0]
        count = len(references)
        if os_name != host.get("os"):
            problems.append(
                f"{count} pin(s), e.g. {example}, require os {os_name}; "
                f"execution platform is {host.get('os')}"
            )
        elif architecture != host_arch:
            problems.append(
                f"{count} pin(s), e.g. {example}, require architecture {architecture}; "
                f"execution platform is {host_arch}"
            )
        elif variant and variant != host_variant:
            problems.append(
                f"{count} pin(s), e.g. {example}, require variant {variant}; "
                f"execution platform variant is {host_variant}"
            )
    return problems


def main(argv: Optional[Iterable[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--resolve", action="store_true",
                      help="resolve all parent references and write the lock")
    mode.add_argument("--check", action="store_true",
                      help="re-resolve and fail if any tag no longer matches the lock")
    mode.add_argument("--check-host", action="store_true",
                      help="offline check that every pin supports the selected "
                           "engine's platform (requires --engine)")
    parser.add_argument("--lock", default=str(LOCK_PATH), help="lock file path")
    parser.add_argument(
        "--engine",
        choices=("docker", "singularity", "apptainer"),
        help=(
            "container engine Nextflow will use; required with --check or "
            "--check-host so the host gate reads the correct platform"
        ),
    )
    args = parser.parse_args(list(argv) if argv is not None else None)

    contract = load_contract()
    lock_path = Path(args.lock)

    if args.resolve:
        try:
            lock = build_lock(contract)
        except ResolveError as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1
        problems = validate_lock(contract, lock)
        if problems:
            for problem in problems:
                print(f"ERROR: {problem}", file=sys.stderr)
            return 1
        write_lock(lock, lock_path)
        platforms = ", ".join(lock["schema"]["supported_platforms"])
        print(f"wrote {len(lock['pins'])} pinned unique parent images to {lock_path}")
        print(f"platform: {platforms}")
        return 0

    if not lock_path.exists():
        print(f"ERROR: lock not found: {lock_path}", file=sys.stderr)
        return 1
    lock = yaml.safe_load(lock_path.read_text(encoding="utf-8"))
    problems = validate_lock(contract, lock)

    host: Optional[Dict[str, Any]] = None
    if args.check or args.check_host:
        if not args.engine:
            print(
                "ERROR: --check and --check-host require --engine "
                "{docker,singularity,apptainer}; the selected Nextflow engine "
                "cannot be inferred safely.",
                file=sys.stderr,
            )
            return 1
        try:
            host = detect_host_platform(args.engine)
        except HostPlatformError as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1

    if args.check:
        try:
            problems.extend(check_against_registry(lock))
        except ResolveError as exc:
            problems.append(str(exc))

    if host is not None:
        problems.extend(check_host_compatibility(lock, host))

    if problems:
        for problem in problems:
            print(f"ERROR: {problem}", file=sys.stderr)
        return 1

    print(f"OK: {len(lock['pins'])} unique parent images pinned and structurally valid")
    if args.check:
        print("OK: every tag still resolves to its locked digest and platform")
    if host is not None:
        platforms = ", ".join(lock["schema"].get("supported_platforms", []))
        print(
            f"OK: execution platform {_platform_label(host)} "
            f"({host['source']}) is covered by {platforms}"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
