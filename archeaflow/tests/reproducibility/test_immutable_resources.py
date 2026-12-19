"""Offline tests for parent container pinning and the 7C.2-B lock.

No registry is contacted here. A fake resolver returns a deterministic
manifest, and the on-disk lock is checked structurally against the contract.
The 7C.2-B additions cover platform metadata, the host-compatibility gate,
registry drift comparison, lock hardening and the INTERPROSCAN Apptainer
containerOptions correction.
"""

from __future__ import annotations

import copy
import hashlib
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "bin"))

import pin_container_images as pin  # noqa: E402

CONTRACT_PATH = REPO / "conf" / "resource_identity.yml"
LOCK_PATH = REPO / "conf" / "container_pins.yml"
MODULES_CONFIG_PATH = REPO / "conf" / "modules.config"
INTERPROSCAN_MODULE_PATH = REPO / "modules" / "local" / "interproscan" / "main.nf"

MANIFEST_MEDIA_TYPE = "application/vnd.docker.distribution.manifest.v2+json"


class UniqueKeyLoader(yaml.SafeLoader):
    """SafeLoader that refuses duplicate mapping keys."""


def _construct_unique_mapping(loader, node, deep=False):
    mapping = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=deep)
        if key in mapping:
            raise ValueError(f"duplicate key {key!r} at line {key_node.start_mark.line + 1}")
        mapping[key] = loader.construct_object(value_node, deep=deep)
    return mapping


UniqueKeyLoader.add_constructor(
    yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _construct_unique_mapping
)


def load_lock():
    return yaml.load(LOCK_PATH.read_text(encoding="utf-8"), Loader=UniqueKeyLoader)


def load_contract():
    return yaml.load(CONTRACT_PATH.read_text(encoding="utf-8"), Loader=UniqueKeyLoader)


def fake_resolution(reference: str, media_type: str = MANIFEST_MEDIA_TYPE):
    # Include the reference so every fake image gets a distinct digest; the
    # lock rejects duplicate digests.
    raw = json.dumps(
        {"schemaVersion": 2, "mediaType": media_type, "reference": reference},
        sort_keys=True,
    ).encode()
    digest = "sha256:" + hashlib.sha256(raw).hexdigest()
    platform_payload = json.dumps(
        {
            "name": reference,
            "manifest": {"mediaType": media_type, "digest": digest},
            "image": {"os": "linux", "architecture": "amd64"},
        }
    )
    inspect_text = (
        f"Name: {reference}\n"
        f"MediaType: {media_type}\n"
        f"Digest:    {digest}\n"
    )

    def runner(command):
        if "--format" in command:
            return subprocess.CompletedProcess(command, 0, platform_payload, "")
        return subprocess.CompletedProcess(command, 0, inspect_text, "")

    def raw_runner(command):
        return subprocess.CompletedProcess(command, 0, raw, b"")

    return runner, raw_runner, digest


def fake_pin(reference: str):
    _runner, _raw, digest = fake_resolution(reference)
    return {
        "declared_reference": reference,
        "resolved_digest": digest,
        "digest_kind": "manifest",
        "media_type": MANIFEST_MEDIA_TYPE,
        "platform": {"os": "linux", "architecture": "amd64", "variant": None},
        "platform_source": "REGISTRY_CONFIG_VIA_IMAGETOOLS",
        "pinned_docker": pin.pinned_docker_reference(reference, digest),
        "pinned_singularity": pin.pinned_singularity_reference(reference, digest),
        "verified": True,
        "verification": "sha256(raw_manifest_bytes) == registry_digest",
        "layers_pulled": False,
    }


def current_identity(entry, **overrides):
    """A resolver result that matches a locked pin unless overridden."""
    identity = {
        "declared_reference": entry["declared_reference"],
        "resolved_digest": entry["resolved_digest"],
        "digest_kind": entry["digest_kind"],
        "media_type": entry["media_type"],
        "platform": copy.deepcopy(entry["platform"]),
        "pinned_docker": entry["pinned_docker"],
        "pinned_singularity": entry["pinned_singularity"],
        "verified": True,
        "layers_pulled": False,
    }
    identity.update(overrides)
    return identity


def single_pin_lock():
    return {"pins": [copy.deepcopy(load_lock()["pins"][0])]}


def interproscan_config_block() -> str:
    text = MODULES_CONFIG_PATH.read_text(encoding="utf-8")
    start = text.index("withName: 'INTERPROSCAN'")
    tail = text[start:]
    end = tail.find("withName:", 10)
    return tail if end == -1 else tail[:end]


# ---------------------------------------------------------------------------
# Registry resolution and digest verification
# ---------------------------------------------------------------------------

def test_resolve_reference_verifies_raw_manifest_hash():
    reference = "quay.io/biocontainers/x:1"
    runner, raw_runner, digest = fake_resolution(reference)
    result = pin.resolve_reference(
        reference, runner=runner, raw_runner=raw_runner
    )
    assert result["resolved_digest"] == digest
    assert result["pinned_docker"] == f"quay.io/biocontainers/x@{digest}"
    assert result["pinned_singularity"] == f"docker://quay.io/biocontainers/x@{digest}"
    assert result["verified"] is True
    assert result["layers_pulled"] is False


def test_resolve_reference_records_platform():
    reference = "quay.io/biocontainers/x:1"
    runner, raw_runner, _digest = fake_resolution(reference)
    result = pin.resolve_reference(
        reference, runner=runner, raw_runner=raw_runner
    )
    assert result["platform"] == {
        "os": "linux",
        "architecture": "amd64",
        "variant": None,
    }
    assert result["platform_source"] == "REGISTRY_CONFIG_VIA_IMAGETOOLS"


def test_resolve_reference_rejects_digest_mismatch():
    runner, _raw, _digest = fake_resolution("example/x:1")

    def bad_raw(command):
        return subprocess.CompletedProcess(command, 0, b"tampered", b"")

    with pytest.raises(pin.ResolveError, match="digest mismatch"):
        pin.resolve_reference("example/x:1", runner=runner, raw_runner=bad_raw)


def test_resolve_reference_rejects_index_media_type():
    index_type = "application/vnd.docker.distribution.manifest.list.v2+json"
    runner, raw_runner, _digest = fake_resolution("example/x:1", media_type=index_type)
    with pytest.raises(pin.ResolveError, match="multi-arch index"):
        pin.resolve_reference("example/x:1", runner=runner, raw_runner=raw_runner)


def test_resolve_reference_rejects_unknown_media_type():
    runner, raw_runner, _digest = fake_resolution(
        "example/x:1", media_type="application/vnd.docker.distribution.manifest.v1+json"
    )
    with pytest.raises(pin.ResolveError, match="unsupported media type"):
        pin.resolve_reference("example/x:1", runner=runner, raw_runner=raw_runner)


def test_parse_platform_json_rejects_index_payload():
    with pytest.raises(pin.ResolveError, match="multi-arch index"):
        pin.parse_platform_json(json.dumps({"image": [{"os": "linux"}]}))


def test_run_text_wraps_missing_binary():
    with pytest.raises(pin.ResolveError, match="not installed or not on PATH"):
        pin._run_text(["definitely-not-a-real-archeaflow-binary"])


def test_strip_tag_preserves_registry_ports():
    assert pin.strip_tag("quay.io/biocontainers/x:1") == "quay.io/biocontainers/x"
    assert pin.strip_tag("registry.example:5000/team/x") == "registry.example:5000/team/x"
    assert pin.strip_tag("registry.example:5000/team/x:1") == "registry.example:5000/team/x"
    assert pin.strip_tag("docker://quay.io/x:1") == "docker://quay.io/x"


# ---------------------------------------------------------------------------
# Contract coverage and lock determinism
# ---------------------------------------------------------------------------

def test_unique_parent_references_collapse_duplicate_images():
    contract = load_contract()
    references = pin.unique_parent_references(contract)
    assert len(references) == 20
    assert sum(len(ids) for _, ids in references) == 24
    assert any(len(ids) == 3 for _, ids in references)  # mash is declared three times


def test_on_disk_lock_covers_every_parent_reference_and_validates():
    contract = load_contract()
    lock = load_lock()
    assert pin.validate_lock(contract, lock) == []
    assert len(lock["pins"]) == 20
    assert len({entry["resolved_digest"] for entry in lock["pins"]}) == 20


def test_lock_is_deterministic_duplicate_key_safe_and_sorted():
    lock = load_lock()
    assert LOCK_PATH.read_text(encoding="utf-8").endswith("\n")
    assert lock["schema"]["stage"] == "7C.2"
    assert lock["schema"]["version"] == pin.LOCK_SCHEMA_VERSION
    assert lock["schema"]["platform_model"] == pin.PLATFORM_MODEL

    references = [entry["declared_reference"] for entry in lock["pins"]]
    assert references == sorted(references)
    assert len(references) == len(set(references)) == 20

    resource_ids = [rid for entry in lock["pins"] for rid in entry["resource_ids"]]
    assert len(resource_ids) == len(set(resource_ids)) == 24

    # Re-serialising and reloading must not change the structure.
    dumped = yaml.safe_dump(lock, sort_keys=False, default_flow_style=False)
    assert yaml.load(dumped, Loader=UniqueKeyLoader) == lock


def test_build_lock_is_deterministic_with_a_fake_resolver():
    contract = load_contract()
    fixed_now = datetime(2026, 12, 2, 12, 0, tzinfo=timezone.utc)

    first = pin.build_lock(contract, resolver=fake_pin, now=fixed_now)
    second = pin.build_lock(contract, resolver=fake_pin, now=fixed_now)
    assert first == second
    assert len(first["pins"]) == 20
    assert first["schema"]["resolved_at"] == "2026-12-02T12:00:00+00:00"
    assert first["schema"]["generated_on"] == "2026-12-02"
    assert first["schema"]["supported_platforms"] == ["linux/amd64"]
    assert pin.validate_lock(contract, first) == []


def test_lock_marks_every_pin_verified_and_layer_free():
    lock = load_lock()
    for entry in lock["pins"]:
        assert pin.DIGEST_RE.fullmatch(entry["resolved_digest"])
        assert entry["verified"] is True
        assert entry["layers_pulled"] is False
        assert entry["pinned_docker"].endswith("@" + entry["resolved_digest"])
        assert entry["pinned_singularity"].startswith("docker://")
        assert entry["digest_kind"] == "manifest"
        assert entry["media_type"] in pin.MANIFEST_MEDIA_TYPES
        assert entry["resource_ids"]


# ---------------------------------------------------------------------------
# Platform metadata and host gate
# ---------------------------------------------------------------------------

def test_lock_records_single_platform_per_pin():
    lock = load_lock()
    for entry in lock["pins"]:
        assert entry["platform"] == {
            "os": "linux",
            "architecture": "amd64",
            "variant": None,
        }
        assert entry["platform_source"] in pin.PLATFORM_SOURCES
    assert lock["schema"]["supported_platforms"] == ["linux/amd64"]


def test_lock_declares_media_type_allowlist():
    lock = load_lock()
    assert lock["schema"]["platform_model"] == pin.PLATFORM_MODEL
    assert lock["schema"]["media_type_allowlist"] == sorted(pin.MANIFEST_MEDIA_TYPES)


def test_lock_platform_matches_contract_platform():
    contract = load_contract()
    lock = load_lock()
    pins = {entry["declared_reference"]: entry for entry in lock["pins"]}
    for item in contract["parent"]["containers"]:
        tag = item["original_tag_reference"]["docker"]
        assert item["platform"] == pins[tag]["platform"]
        assert item["platform_source"] == pins[tag]["platform_source"]


def test_host_compatibility_accepts_supported_host():
    lock = load_lock()
    host = {"os": "linux", "architecture": "amd64", "variant": None}
    assert pin.check_host_compatibility(lock, host) == []


def test_host_compatibility_normalises_x86_64():
    lock = load_lock()
    host = {"os": "linux", "architecture": "x86_64", "variant": None}
    assert pin.check_host_compatibility(lock, host) == []


def test_host_compatibility_rejects_arm64():
    lock = load_lock()
    host = {"os": "linux", "architecture": "arm64", "variant": None}
    problems = pin.check_host_compatibility(lock, host)
    assert problems
    assert all("require architecture amd64" in problem for problem in problems)


def test_host_compatibility_rejects_other_os():
    lock = load_lock()
    host = {"os": "darwin", "architecture": "amd64", "variant": None}
    problems = pin.check_host_compatibility(lock, host)
    assert problems
    assert all("require os linux" in problem for problem in problems)


def test_host_compatibility_rejects_unrecorded_platform():
    lock = single_pin_lock()
    del lock["pins"][0]["platform"]
    problems = pin.check_host_compatibility(
        lock, {"os": "linux", "architecture": "amd64", "variant": None}
    )
    assert problems == [f"{lock['pins'][0]['declared_reference']}: platform is not recorded"]


def test_host_compatibility_rejects_variant_mismatch():
    lock = single_pin_lock()
    lock["pins"][0]["platform"] = {
        "os": "linux",
        "architecture": "arm64",
        "variant": "v8",
    }
    problems = pin.check_host_compatibility(
        lock, {"os": "linux", "architecture": "arm64", "variant": None}
    )
    assert problems
    assert all("require variant v8" in problem for problem in problems)


def test_normalise_architecture_aliases():
    assert pin.normalise_architecture("x86_64") == "amd64"
    assert pin.normalise_architecture("aarch64") == "arm64"
    assert pin.normalise_architecture("ARM64") == "arm64"
    assert pin.normalise_architecture(None) == ""


def test_detect_docker_platform_uses_docker_engine():
    def runner(command):
        return subprocess.CompletedProcess(command, 0, "linux/amd64\n", "")

    host = pin.detect_host_platform("docker", runner=runner)
    assert host == {
        "os": "linux",
        "architecture": "amd64",
        "variant": None,
        "source": "DOCKER_ENGINE",
    }


def test_detect_docker_platform_fails_when_docker_unavailable():
    def runner(command):
        return subprocess.CompletedProcess(
            command, 1, "", "Cannot connect to the Docker daemon"
        )

    with pytest.raises(pin.HostPlatformError, match="Docker"):
        pin.detect_host_platform("docker", runner=runner)


def test_detect_docker_platform_wraps_missing_binary():
    def runner(command):
        raise pin.ResolveError("'docker' is not installed or not on PATH")

    with pytest.raises(pin.HostPlatformError, match="could not be read"):
        pin.detect_host_platform("docker", runner=runner)


def test_detect_singularity_uses_host_not_docker():
    called = []

    def docker_runner(command):
        called.append(command)
        return subprocess.CompletedProcess(command, 0, "linux/arm64\n", "")

    host = pin.detect_host_platform(
        "singularity",
        runner=docker_runner,
        host_reader=lambda: ("Linux", "x86_64"),
    )
    assert host == {
        "os": "linux",
        "architecture": "amd64",
        "variant": None,
        "source": "EXECUTION_HOST",
    }
    assert called == [], "Docker must not be consulted for Singularity"


def test_detect_apptainer_uses_host_not_docker():
    called = []

    def docker_runner(command):
        called.append(command)
        return subprocess.CompletedProcess(command, 0, "linux/arm64\n", "")

    host = pin.detect_host_platform(
        "apptainer",
        runner=docker_runner,
        host_reader=lambda: ("Linux", "aarch64"),
    )
    assert host == {
        "os": "linux",
        "architecture": "arm64",
        "variant": None,
        "source": "EXECUTION_HOST",
    }
    assert called == [], "Docker must not be consulted for Apptainer"


def test_detect_unknown_or_unspecified_engine_fails_closed():
    for engine in (None, "", "podman"):
        with pytest.raises(pin.HostPlatformError, match="unknown"):
            pin.detect_host_platform(engine)


def test_check_host_cli_requires_engine(capsys):
    code = pin.main(["--check-host"])
    captured = capsys.readouterr()
    assert code == 1
    assert "--engine" in captured.err


def test_check_cli_requires_engine_before_registry_access(capsys):
    # --check includes the host gate, so it must not guess an engine. It exits
    # before any registry resolution would occur.
    code = pin.main(["--check"])
    captured = capsys.readouterr()
    assert code == 1
    assert "--engine" in captured.err


def test_check_host_cli_docker_pass(capsys, monkeypatch):
    monkeypatch.setattr(
        pin,
        "detect_host_platform",
        lambda engine, **kwargs: {
            "os": "linux",
            "architecture": "amd64",
            "variant": None,
            "source": "DOCKER_ENGINE",
        },
    )
    assert pin.main(["--check-host", "--engine", "docker"]) == 0
    out = capsys.readouterr().out
    assert "execution platform linux/amd64 (DOCKER_ENGINE)" in out


def test_check_host_cli_docker_unavailable_fails(capsys, monkeypatch):
    def fail(engine, **kwargs):
        raise pin.HostPlatformError(
            "selected engine is docker but 'docker version' failed"
        )

    monkeypatch.setattr(pin, "detect_host_platform", fail)
    assert pin.main(["--check-host", "--engine", "docker"]) == 1
    assert "docker version" in capsys.readouterr().err


def test_check_host_cli_singularity_incompatible_fails(capsys, monkeypatch):
    monkeypatch.setattr(
        pin,
        "detect_host_platform",
        lambda engine, **kwargs: {
            "os": "linux",
            "architecture": "arm64",
            "variant": None,
            "source": "EXECUTION_HOST",
        },
    )
    assert pin.main(["--check-host", "--engine", "singularity"]) == 1
    err = capsys.readouterr().err
    assert "require architecture amd64" in err
    assert "execution platform is arm64" in err


def test_check_host_cli_apptainer_incompatible_fails(capsys, monkeypatch):
    monkeypatch.setattr(
        pin,
        "detect_host_platform",
        lambda engine, **kwargs: {
            "os": "linux",
            "architecture": "arm64",
            "variant": None,
            "source": "EXECUTION_HOST",
        },
    )
    assert pin.main(["--check-host", "--engine", "apptainer"]) == 1
    err = capsys.readouterr().err
    assert "require architecture amd64" in err
    assert "execution platform is arm64" in err


# ---------------------------------------------------------------------------
# Lock hardening
# ---------------------------------------------------------------------------

def test_validate_lock_reports_missing_pin():
    contract = load_contract()
    lock = load_lock()
    broken = {"schema": lock["schema"], "pins": lock["pins"][1:]}
    problems = pin.validate_lock(contract, broken)
    assert any("missing pins" in problem for problem in problems)


def test_validate_lock_reports_bad_digest_and_unverified_flag():
    contract = load_contract()
    lock = load_lock()
    tampered = copy.deepcopy(lock)
    tampered["pins"][0]["resolved_digest"] = "sha256:" + "0" * 64
    tampered["pins"][1]["verified"] = False
    problems = pin.validate_lock(contract, tampered)
    assert any("pinned_docker does not match digest" in problem for problem in problems)
    assert any("not marked verified" in problem for problem in problems)
    assert pin.validate_lock(contract, lock) == []


def test_validate_lock_rejects_missing_platform():
    contract = load_contract()
    lock = copy.deepcopy(load_lock())
    del lock["pins"][0]["platform"]
    problems = pin.validate_lock(contract, lock)
    assert any("platform metadata is missing" in problem for problem in problems)


def test_validate_lock_rejects_unknown_platform_source():
    contract = load_contract()
    lock = copy.deepcopy(load_lock())
    lock["pins"][0]["platform_source"] = "TRUST_ME"
    problems = pin.validate_lock(contract, lock)
    assert any("unknown platform_source" in problem for problem in problems)


def test_validate_lock_rejects_duplicate_pin_reference():
    contract = load_contract()
    lock = copy.deepcopy(load_lock())
    lock["pins"].append(copy.deepcopy(lock["pins"][0]))
    problems = pin.validate_lock(contract, lock)
    assert any("duplicate pin references" in problem for problem in problems)


def test_validate_lock_rejects_duplicate_digest():
    contract = load_contract()
    lock = copy.deepcopy(load_lock())
    lock["pins"][1]["resolved_digest"] = lock["pins"][0]["resolved_digest"]
    problems = pin.validate_lock(contract, lock)
    assert any("duplicate digest" in problem for problem in problems)


def test_validate_lock_rejects_disallowed_media_type():
    contract = load_contract()
    lock = copy.deepcopy(load_lock())
    lock["pins"][0]["media_type"] = (
        "application/vnd.docker.distribution.manifest.v1+json"
    )
    problems = pin.validate_lock(contract, lock)
    assert any("disallowed media type" in problem for problem in problems)


def test_validate_lock_rejects_index_digest_kind():
    contract = load_contract()
    lock = copy.deepcopy(load_lock())
    lock["pins"][0]["digest_kind"] = "manifest_list"
    problems = pin.validate_lock(contract, lock)
    assert any("digest_kind must be 'manifest'" in problem for problem in problems)


def test_validate_lock_rejects_wrong_schema_version():
    contract = load_contract()
    lock = copy.deepcopy(load_lock())
    lock["schema"]["version"] = 1
    problems = pin.validate_lock(contract, lock)
    assert any("schema version" in problem for problem in problems)


def test_validate_lock_rejects_supported_platforms_mismatch():
    contract = load_contract()
    lock = copy.deepcopy(load_lock())
    lock["schema"]["supported_platforms"] = ["linux/arm64"]
    problems = pin.validate_lock(contract, lock)
    assert any("supported_platforms" in problem for problem in problems)


def test_validate_lock_rejects_media_type_allowlist_mismatch():
    contract = load_contract()
    lock = copy.deepcopy(load_lock())
    lock["schema"]["media_type_allowlist"] = [MANIFEST_MEDIA_TYPE]
    problems = pin.validate_lock(contract, lock)
    assert any("media_type_allowlist" in problem for problem in problems)


def test_validate_lock_rejects_missing_original_tag_reference():
    contract = copy.deepcopy(load_contract())
    del contract["parent"]["containers"][0]["original_tag_reference"]
    problems = pin.validate_lock(contract, load_lock())
    assert any("original_tag_reference.docker is missing" in problem for problem in problems)


def test_validate_lock_rejects_pinned_digest_as_original_tag():
    contract = copy.deepcopy(load_contract())
    item = contract["parent"]["containers"][0]
    item["original_tag_reference"]["docker"] = item["declared_reference"]["docker"]
    problems = pin.validate_lock(contract, load_lock())
    assert any("equals the pinned reference" in problem for problem in problems)


def test_write_lock_is_atomic_and_leaves_no_temp_file(tmp_path):
    lock = load_lock()
    destination = tmp_path / "container_pins.yml"
    pin.write_lock(lock, destination)

    assert destination.exists()
    assert yaml.load(destination.read_text(encoding="utf-8"), Loader=UniqueKeyLoader) == lock
    assert [path.name for path in tmp_path.iterdir()] == ["container_pins.yml"]
    assert destination.read_text(encoding="utf-8").endswith("\n")


# ---------------------------------------------------------------------------
# Registry drift detection
# ---------------------------------------------------------------------------

def test_check_against_registry_passes_when_identical():
    lock = single_pin_lock()
    entry = lock["pins"][0]
    problems = pin.check_against_registry(lock, resolver=lambda ref: current_identity(entry))
    assert problems == []


def test_check_against_registry_detects_digest_drift():
    lock = single_pin_lock()
    entry = lock["pins"][0]
    new_digest = "sha256:" + "1" * 64
    problems = pin.check_against_registry(
        lock,
        resolver=lambda ref: current_identity(entry, resolved_digest=new_digest),
    )
    assert any("resolved_digest drifted" in problem for problem in problems)


def test_check_against_registry_detects_tag_deletion():
    lock = single_pin_lock()

    def resolver(reference):
        raise pin.ResolveError(f"cannot inspect {reference!r}: manifest unknown")

    problems = pin.check_against_registry(lock, resolver=resolver)
    assert any("manifest unknown" in problem for problem in problems)


def test_check_against_registry_detects_media_type_drift():
    lock = single_pin_lock()
    entry = lock["pins"][0]
    problems = pin.check_against_registry(
        lock,
        resolver=lambda ref: current_identity(
            entry, media_type="application/vnd.oci.image.manifest.v1+json"
        ),
    )
    assert any("media_type drifted" in problem for problem in problems)


def test_check_against_registry_detects_platform_drift():
    lock = single_pin_lock()
    entry = lock["pins"][0]
    problems = pin.check_against_registry(
        lock,
        resolver=lambda ref: current_identity(
            entry, platform={"os": "linux", "architecture": "arm64", "variant": None}
        ),
    )
    assert any("platform drifted" in problem for problem in problems)


def test_check_against_registry_detects_pinned_reference_drift():
    lock = single_pin_lock()
    entry = lock["pins"][0]
    problems = pin.check_against_registry(
        lock,
        resolver=lambda ref: current_identity(
            entry, pinned_docker="example/x@sha256:" + "2" * 64
        ),
    )
    assert any("pinned_docker drifted" in problem for problem in problems)


# ---------------------------------------------------------------------------
# Apptainer / containerOptions correction
# ---------------------------------------------------------------------------

def test_interproscan_apptainer_container_options():
    block = interproscan_config_block()
    assert (
        "(workflow.containerEngine == 'singularity' || "
        "workflow.containerEngine == 'apptainer')"
    ) in block
    assert "--bind ${params.interproscan_db}:/opt/interproscan/data" in block
    # The Docker branch is still the only one that uses -v/--entrypoint.
    assert "-v ${params.interproscan_db}:/opt/interproscan/data:ro" in block


def test_interproscan_module_preflight_names_apptainer():
    text = INTERPROSCAN_MODULE_PATH.read_text(encoding="utf-8")
    assert "-profile docker, singularity or apptainer" in text
    assert "-profile docker / singularity / apptainer" in text


# ---------------------------------------------------------------------------
# Child workflows remain out of scope
# ---------------------------------------------------------------------------

def test_child_images_remain_inventory_only_and_unpinned():
    contract = load_contract()
    assert contract["container_pinning"]["child_images"]["status"] == (
        "INVENTORY_ONLY_NOT_PINNED"
    )
    for workflow in contract["child_workflows"]:
        for declaration in workflow["declarations"]:
            for key in ("singularity", "docker", "all_engines"):
                reference = declaration.get(key)
                if reference:
                    assert "@sha256:" not in reference or reference.startswith(
                        "https://community-cr-prod.seqera.io/"
                    )
