import hashlib
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "bin"))
import adapter_dispatch_paths as paths  # noqa: E402


def test_bundle_dir_is_deterministic():
    first = paths.bundle_dir("funcscan", "funcscan-abc123")
    second = paths.bundle_dir("funcscan", "funcscan-abc123")
    assert first == second
    assert first.startswith("dispatch_bundle/funcscan/funcscan-abc123-")


def test_bundle_dir_changes_with_adapter_or_run_id():
    base = paths.bundle_dir("funcscan", "run-1")
    assert base != paths.bundle_dir("mag", "run-1")
    assert base != paths.bundle_dir("funcscan", "run-2")


def test_bundle_dir_uses_contract_hash():
    expected = hashlib.sha256(b"funcscan\0run-1").hexdigest()[:8]
    assert paths.bundle_dir("funcscan", "run-1") == (
        f"dispatch_bundle/funcscan/run-1-{expected}"
    )


def test_sanitizes_unsafe_components_without_colliding():
    assert paths.bundle_dir("funcscan", "run 1").startswith(
        "dispatch_bundle/funcscan/run_1-"
    )
    assert paths.bundle_dir("funcscan", "run/1").startswith(
        "dispatch_bundle/funcscan/run_1-"
    )
    assert paths.bundle_dir("funcscan", "run 1") != paths.bundle_dir(
        "funcscan", "run/1"
    )


def test_distinct_raw_adapters_that_sanitize_alike_do_not_collide():
    spaced = paths.bundle_dir("func scan", "run-1")
    slashed = paths.bundle_dir("func/scan", "run-1")
    assert spaced != slashed
    assert spaced.startswith("dispatch_bundle/func_scan/run-1-")
    assert slashed.startswith("dispatch_bundle/func_scan/run-1-")
    expected = hashlib.sha256(b"func scan\0run-1").hexdigest()[:8]
    assert spaced.endswith(expected)


def test_component_length_boundary_is_accepted():
    value = "a" * paths.MAX_COMPONENT_LENGTH
    assert paths.sanitize_component(value, "run_id") == value
    bundle = paths.bundle_dir("funcscan", value)
    assert len(os.path.basename(bundle)) == paths.MAX_COMPONENT_LENGTH + 9


@pytest.mark.parametrize(
    "value",
    [
        "a" * (paths.MAX_COMPONENT_LENGTH + 1),
        "a" * 5000,
    ],
)
def test_rejects_component_longer_than_max(value):
    with pytest.raises(paths.DispatchPathError, match="too long after sanitization"):
        paths.sanitize_component(value, "run_id")


def test_rejects_nul_bytes():
    with pytest.raises(paths.DispatchPathError, match="NUL byte"):
        paths.sanitize_component("run\0id", "run_id")


@pytest.mark.parametrize("value", ["", "   ", ".", "..", "..."])
def test_rejects_empty_or_dot_components(value):
    with pytest.raises(paths.DispatchPathError):
        paths.sanitize_component(value, "run_id")
