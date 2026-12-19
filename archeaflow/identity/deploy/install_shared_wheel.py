#!/usr/bin/env python3
"""Build one identity wheel offline and install it into both runtimes.

This script never uses the network or a package registry.  It builds from the
canonical parent source tree in a temporary directory, publishes the wheel to
an external wheelhouse, installs that exact wheel into the supplied parent and
adapter Python 3.12.4 executables, and writes runtime provenance records.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

EXPECTED_PYTHON = "3.12.4"
EXPECTED_VERSION = "1.1.0"
DISTRIBUTION_NAME = "archeaflow_identity"
CONSOLE_SCRIPT = "archeaflow-identity"


def _python_version(python: str) -> str:
    completed = subprocess.run(
        [python, "--version"],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        check=True,
    )
    output = completed.stdout.strip()
    prefix = "Python "
    if not output.startswith(prefix):
        raise RuntimeError(f"unable to parse Python version from {python!r}: {output!r}")
    return output[len(prefix) :].split()[0]


def _require_runtime(python: str, label: str) -> None:
    version = _python_version(python)
    if version != EXPECTED_PYTHON:
        raise RuntimeError(
            f"{label} Python is {version}; exactly {EXPECTED_PYTHON} is required"
        )


def _clean_env() -> dict[str, str]:
    env = dict(os.environ)
    env.pop("PYTHONPATH", None)
    return env


def _discover_setupsite(explicit: str | None) -> Path:
    candidates: list[Path] = []
    if explicit:
        candidates.append(Path(explicit))
    env_value = os.environ.get("ARCHEAFLOW_BUILD_SITE_PACKAGES")
    if env_value:
        candidates.append(Path(env_value))
    candidates.append(
        Path("/opt/miniconda3/envs/archeaflow/lib/python3.10/site-packages")
    )
    for candidate in candidates:
        if (candidate / "setuptools" / "build_meta.py").is_file() and (
            candidate / "wheel"
        ).is_dir():
            return candidate
    raise RuntimeError(
        "No offline setuptools/wheel installation found. Pass "
        "--setuptools-site-packages or set ARCHEAFLOW_BUILD_SITE_PACKAGES."
    )


def _build_wheel_offline(
    source_root: Path, build_python: str, wheelhouse: Path, setuptools_site: Path
) -> Path:
    if not source_root.is_dir():
        raise RuntimeError(f"canonical identity source not found: {source_root}")
    wheelhouse.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="archeaflow-identity-build-") as temporary:
        build_source = Path(temporary) / "source"
        build_source.mkdir()
        shutil.copy2(source_root / "pyproject.toml", build_source / "pyproject.toml")
        shutil.copytree(source_root / "src", build_source / "src")

        code = """
import json
import sys
sys.path.insert(0, sys.argv[1])
from setuptools.build_meta import build_wheel
print(json.dumps({"wheel": build_wheel(sys.argv[2])}))
"""
        completed = subprocess.run(
            [
                build_python,
                "-c",
                code,
                str(setuptools_site),
                str(wheelhouse),
            ],
            cwd=str(build_source),
            env=_clean_env(),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            check=False,
        )
        if completed.returncode != 0:
            raise RuntimeError(
                "wheel build failed:\n"
                f"stdout:\n{completed.stdout}\nstderr:\n{completed.stderr}"
            )
        payload = json.loads(completed.stdout.strip().splitlines()[-1])
        wheel_path = wheelhouse / payload["wheel"]
        if not wheel_path.is_file():
            raise RuntimeError(f"wheel build did not produce {wheel_path}")
        return wheel_path


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _install_wheel(python: str, wheel: Path, label: str) -> None:
    completed = subprocess.run(
        [
            python,
            "-m",
            "pip",
            "install",
            "--no-index",
            "--no-deps",
            "--force-reinstall",
            str(wheel),
        ],
        env=_clean_env(),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        check=False,
    )
    if completed.returncode != 0:
        raise RuntimeError(f"{label} wheel installation failed:\n{completed.stdout}")


def _verify_installed_api(python: str, label: str) -> None:
    code = f"""
import archeaflow_identity as af
assert af.VERSION == {EXPECTED_VERSION!r}, af.VERSION
assert af.H([{EXPECTED_VERSION!r}, 1]) == af.H([{EXPECTED_VERSION!r}, 1])
assert af.sample_id("biosample", "biosample", "SAMN00000001")
assert af.normalize_label("  sample  ") == "sample"
print(af.VERSION)
"""
    env = _clean_env()
    completed = subprocess.run(
        [python, "-c", code],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        check=False,
    )
    if completed.returncode != 0 or completed.stdout.strip() != EXPECTED_VERSION:
        raise RuntimeError(
            f"{label} installed Python API verification failed:\n{completed.stdout}"
        )


def _find_console_script(python: str) -> Path:
    unresolved = Path(python).parent / CONSOLE_SCRIPT
    resolved = Path(python).resolve().parent / CONSOLE_SCRIPT
    for candidate in (unresolved, resolved):
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return candidate
    raise RuntimeError(f"installed CLI not found for {python!r}")


def _verify_installed_cli(
    python: str, provenance_path: Path, label: str
) -> dict[str, Any]:
    cli = _find_console_script(python)
    env = _clean_env()
    env["PATH"] = str(cli.parent) + os.pathsep + env.get("PATH", "")
    env["ARCHEAFLOW_IDENTITY_PROVENANCE"] = str(provenance_path)
    completed = subprocess.run(
        [str(cli), "preflight"],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        check=False,
    )
    if completed.returncode != 0:
        raise RuntimeError(f"{label} installed CLI preflight failed:\n{completed.stdout}")
    return json.loads(completed.stdout.strip().splitlines()[-1])


def _write_provenance(
    path: Path, wheel: Path, wheel_digest: str, python_version: str
) -> None:
    payload = {
        "implementation": "archeaflow_identity",
        "distribution": DISTRIBUTION_NAME,
        "package_version": EXPECTED_VERSION,
        "python_version": python_version,
        "wheel_name": wheel.name,
        "wheel_sha256": wheel_digest,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, sort_keys=True, separators=(",", ":")) + "\n",
        encoding="utf-8",
    )


def main(argv: list[str] | None = None) -> int:
    script_root = Path(__file__).resolve().parents[1]
    default_wheelhouse = (
        Path.home() / ".cache" / "archeaflow" / "identity" / EXPECTED_VERSION
    )
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-root", type=Path, default=script_root)
    parser.add_argument("--build-python", default="/usr/local/bin/python3.12")
    parser.add_argument("--parent-python", default="/usr/local/bin/python3.12")
    parser.add_argument("--adapter-python", required=True)
    parser.add_argument("--wheelhouse", type=Path, default=default_wheelhouse)
    parser.add_argument(
        "--setuptools-site-packages",
        default=None,
        help="offline directory containing setuptools and wheel",
    )
    parser.add_argument(
        "--parent-provenance", type=Path, default=None
    )
    parser.add_argument(
        "--adapter-provenance", type=Path, default=None
    )
    args = parser.parse_args(argv)

    _require_runtime(args.build_python, "build")
    _require_runtime(args.parent_python, "parent")
    _require_runtime(args.adapter_python, "adapter")

    setuptools_site = _discover_setupsite(args.setuptools_site_packages)
    wheel = _build_wheel_offline(
        args.source_root.resolve(), args.build_python, args.wheelhouse.resolve(), setuptools_site
    )
    wheel_digest = _sha256(wheel)

    parent_provenance = args.parent_provenance or args.wheelhouse / "parent.provenance.json"
    adapter_provenance = args.adapter_provenance or args.wheelhouse / "adapter.provenance.json"

    results: dict[str, Any] = {
        "wheel": str(wheel),
        "wheel_sha256": wheel_digest,
        "package_version": EXPECTED_VERSION,
        "setuptools_site_packages": str(setuptools_site),
    }

    for label, python, provenance in (
        ("parent", args.parent_python, parent_provenance),
        ("adapter", args.adapter_python, adapter_provenance),
    ):
        _install_wheel(python, wheel, label)
        _verify_installed_api(python, label)
        _write_provenance(
            provenance.resolve(), wheel, wheel_digest, _python_version(python)
        )
        cli_result = _verify_installed_cli(python, provenance.resolve(), label)
        results[label] = {
            "python": python,
            "provenance": str(provenance.resolve()),
            "cli_status": cli_result["status"],
        }

    print(json.dumps(results, sort_keys=True, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
