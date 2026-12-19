"""Tests for bin/reproducibility_preflight.py (Stage 7C.2-C).

The properties that matter:

* a database passes only when every file was read and the manifest was
  authenticated by an external digest (``CONTENT_VERIFIED``);
* a missing anchor, a tampered tree, a shallow manifest, or a trust file
  stored inside the authenticated tree fails closed;
* the container lock is validated offline and the host gate uses the selected
  engine, without registry access;
* no success receipt survives a failed run.

No real database, registry, Docker daemon, or child pipeline is used.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "bin"))

import database_manifest as dm  # noqa: E402
import pin_container_images as pin  # noqa: E402
import reproducibility_preflight as rp  # noqa: E402

LOCK = REPO / "conf" / "container_pins.yml"
CONTRACT = REPO / "conf" / "resource_identity.yml"
RESOURCE_ID = "archeaflow.database.core.checkm2"


def make_db(root: Path, files: dict[str, bytes]) -> Path:
    db = root / "db"
    db.mkdir()
    for name, content in files.items():
        target = db / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
    return db


def write_trust(
    path: Path,
    anchors: dict,
) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        yaml.safe_dump(
            {
                "schema": {
                    "id": rp.TRUST_SCHEMA_ID,
                    "version": rp.TRUST_SCHEMA_VERSION,
                },
                "trust_anchors": anchors,
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    return path


def enroll(
    root: Path,
    db: Path,
    *,
    resource_id: str = RESOURCE_ID,
    deep: bool = True,
    manifest_dir: Path | None = None,
) -> tuple[Path, Path, dict]:
    manifest_dir = manifest_dir or (root / "trust")
    manifest_path = manifest_dir / f"{resource_id}.manifest.json"
    manifest = dm.record_manifest(db, deep=deep)
    dm.write_manifest(manifest, manifest_path)
    digest = dm.sha256_file(manifest_path)
    anchor = {
        "manifest_path": str(manifest_path),
        "manifest_sha256": "sha256:" + digest,
        "database_path": str(db),
        "established_by": "test",
        "established_on": "2026-12-02",
    }
    trust_path = write_trust(root / "trust.yml", {resource_id: anchor})
    return trust_path, manifest_path, anchor


def verify(root: Path, db: Path, anchor: dict) -> dict:
    _validated_anchor, manifest_path, expected = rp._anchor_for(
        {"resource_id": RESOURCE_ID, "path": str(db)},
        {RESOURCE_ID: anchor},
        trust_path_arg(root),
    )
    return rp.verify_database(
        {"resource_id": RESOURCE_ID, "path": str(db)},
        manifest_path,
        expected,
        dm,
    )


def trust_path_arg(root: Path) -> Path:
    return root / "trust.yml"


def requirements_file(root: Path, db: Path) -> Path:
    path = root / "requirements.json"
    path.write_text(
        json.dumps([{"resource_id": RESOURCE_ID, "path": str(db)}]),
        encoding="utf-8",
    )
    return path


def fake_linux_amd64(engine: str) -> dict:
    assert engine in {"docker", "singularity", "apptainer"}
    return {
        "os": "linux",
        "architecture": "amd64",
        "variant": None,
        "source": "TEST",
    }


# ---------------------------------------------------------------------------
# Database integrity
# ---------------------------------------------------------------------------


def test_deep_authenticated_verification_passes(tmp_path):
    db = make_db(tmp_path, {"a.txt": b"alpha", "nested/b.bin": b"beta"})
    trust_path, manifest_path, anchor = enroll(tmp_path, db)

    result = verify(tmp_path, db, anchor)

    assert result["status"] == dm.CONTENT_VERIFIED
    assert result["content_verified"] is True
    assert result["manifest_authenticated"] == "AUTHENTICATED"
    assert result["deep"] is True
    assert result["files_read"] == 2
    assert result["manifest_sha256"] == dm.sha256_file(manifest_path)
    assert trust_path.exists()


def test_tampered_database_fails_closed(tmp_path):
    db = make_db(tmp_path, {"a.txt": b"alpha"})
    _, _, anchor = enroll(tmp_path, db)
    (db / "a.txt").write_bytes(b"tampered")

    with pytest.raises(rp.PreflightError, match="CONTENT_VERIFIED"):
        verify(tmp_path, db, anchor)


def test_missing_trust_anchor_fails_closed(tmp_path):
    db = make_db(tmp_path, {"a.txt": b"alpha"})
    write_trust(tmp_path / "trust.yml", {})

    with pytest.raises(rp.PreflightError, match="no trust anchor"):
        rp._anchor_for(
            {"resource_id": RESOURCE_ID, "path": str(db)},
            {},
            tmp_path / "trust.yml",
        )


def test_manifest_digest_mismatch_fails_closed(tmp_path):
    db = make_db(tmp_path, {"a.txt": b"alpha"})
    _, _, anchor = enroll(tmp_path, db)
    anchor = dict(anchor)
    anchor["manifest_sha256"] = "sha256:" + ("0" * 64)

    with pytest.raises(rp.PreflightError, match="CONTENT_VERIFIED"):
        verify(tmp_path, db, anchor)


def test_trust_file_inside_database_is_rejected(tmp_path):
    db = make_db(tmp_path, {"a.txt": b"alpha"})
    _, manifest_path, anchor = enroll(tmp_path, db)
    inside = db / "trust.yml"
    write_trust(inside, {RESOURCE_ID: anchor})

    with pytest.raises(rp.PreflightError, match="inside the database"):
        rp._anchor_for(
            {"resource_id": RESOURCE_ID, "path": str(db)},
            {RESOURCE_ID: anchor},
            inside,
        )
    # The manifest itself stayed outside; only the trust file was moved.
    assert not manifest_path.resolve().is_relative_to(db.resolve())


def test_manifest_inside_database_is_rejected(tmp_path):
    db = make_db(tmp_path, {"a.txt": b"alpha"})
    manifest_path = db / "manifest.json"
    dm.write_manifest(dm.record_manifest(db, deep=True, exclude_paths=[manifest_path]), manifest_path)
    anchor = {
        "manifest_path": str(manifest_path),
        "manifest_sha256": "sha256:" + dm.sha256_file(manifest_path),
        "database_path": str(db),
    }
    trust_path = write_trust(tmp_path / "trust.yml", {RESOURCE_ID: anchor})

    with pytest.raises(rp.PreflightError, match="manifest .* inside the database"):
        rp._anchor_for(
            {"resource_id": RESOURCE_ID, "path": str(db)},
            {RESOURCE_ID: anchor},
            trust_path,
        )


def test_shallow_manifest_is_rejected(tmp_path):
    db = make_db(tmp_path, {"a.txt": b"alpha"})
    _, _, anchor = enroll(tmp_path, db, deep=False)

    with pytest.raises(rp.PreflightError, match="not recorded with --deep"):
        verify(tmp_path, db, anchor)


# ---------------------------------------------------------------------------
# Container lock and host gate
# ---------------------------------------------------------------------------


def test_container_lock_validates_offline(monkeypatch):
    monkeypatch.setattr(pin, "detect_host_platform", fake_linux_amd64)

    result = rp.check_container_lock(LOCK, CONTRACT, "docker", pin)

    assert result["structural_validation"] == "PASS"
    assert result["host_compatibility"] == "PASS"
    assert result["engine"] == "docker"
    assert result["pin_count"] == 20
    assert result["registry_access"] == "NONE"
    assert result["registry_tag_drift_checked"] is False
    assert result["runtime_image_identity_proven"] is False
    assert result["submit_host_only"] is True


def test_container_host_mismatch_fails(monkeypatch):
    monkeypatch.setattr(
        pin,
        "detect_host_platform",
        lambda engine: {
            "os": "darwin",
            "architecture": "arm64",
            "variant": None,
            "source": "TEST",
        },
    )

    with pytest.raises(rp.PreflightError, match="host compatibility"):
        rp.check_container_lock(LOCK, CONTRACT, "docker", pin)


def test_container_structural_problem_fails(tmp_path):
    lock = yaml.safe_load(LOCK.read_text(encoding="utf-8"))
    lock["pins"] = lock["pins"][:-1]
    broken = tmp_path / "container_pins.yml"
    broken.write_text(yaml.safe_dump(lock, sort_keys=False), encoding="utf-8")

    with pytest.raises(rp.PreflightError, match="structural validation"):
        rp.check_container_lock(broken, CONTRACT, "docker", pin)


def test_unknown_engine_fails_closed():
    with pytest.raises(rp.PreflightError, match="engine is unknown"):
        rp.check_container_lock(LOCK, CONTRACT, "conda", pin)


# ---------------------------------------------------------------------------
# Receipt lifecycle
# ---------------------------------------------------------------------------


def test_report_is_written_only_on_success(tmp_path, monkeypatch):
    monkeypatch.setattr(pin, "detect_host_platform", fake_linux_amd64)
    db = make_db(tmp_path, {"a.txt": b"alpha"})
    _, _, _ = enroll(tmp_path, db)
    report_path = tmp_path / "reproducibility_preflight.json"

    report, errors = rp.run_preflight(
        report_path=report_path,
        container_lock=LOCK,
        container_contract=CONTRACT,
        engine="docker",
        trust_path=tmp_path / "trust.yml",
        requirements_path=requirements_file(tmp_path, db),
        database_manifest_module=dm,
        pin_module=pin,
    )
    assert errors == []
    assert report["status"] == "PASS"
    assert report_path.exists()

    # Tamper after success: the next run must fail and remove the receipt.
    (db / "a.txt").write_bytes(b"tampered")
    report2, errors2 = rp.run_preflight(
        report_path=report_path,
        container_lock=LOCK,
        container_contract=CONTRACT,
        engine="docker",
        trust_path=tmp_path / "trust.yml",
        requirements_path=requirements_file(tmp_path, db),
        database_manifest_module=dm,
        pin_module=pin,
    )
    assert report2 is None
    assert any("CONTENT_VERIFIED" in error or "MISMATCH" in error for error in errors2)
    assert not report_path.exists()


def test_cli_end_to_end_on_matching_host(tmp_path):
    import platform as host_platform

    host_os = host_platform.system().lower()
    host_arch = pin.normalise_architecture(host_platform.machine())

    lock = yaml.safe_load(LOCK.read_text(encoding="utf-8"))
    for entry in lock["pins"]:
        entry["platform"] = {
            "os": host_os,
            "architecture": host_arch,
            "variant": None,
        }
    lock["schema"]["supported_platforms"] = [f"{host_os}/{host_arch}"]
    lock_path = tmp_path / "container_pins.yml"
    lock_path.write_text(yaml.safe_dump(lock, sort_keys=False), encoding="utf-8")

    db = make_db(tmp_path, {"a.txt": b"alpha"})
    enroll(tmp_path, db)
    report_path = tmp_path / "reproducibility_preflight.json"

    code = rp.main(
        [
            "--report",
            str(report_path),
            "--container-lock",
            str(lock_path),
            "--container-contract",
            str(CONTRACT),
            "--engine",
            "singularity",
            "--database-trust",
            str(tmp_path / "trust.yml"),
            "--database-requirements",
            str(requirements_file(tmp_path, db)),
        ]
    )

    assert code == 0
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["status"] == "PASS"
    assert report["container_lock"]["host_compatibility"] == "PASS"
    assert report["container_lock"]["registry_access"] == "NONE"
    assert report["database_integrity"]["databases"][0]["status"] == dm.CONTENT_VERIFIED


def test_missing_anchor_blocks_without_writing_report(tmp_path, monkeypatch):
    monkeypatch.setattr(pin, "detect_host_platform", fake_linux_amd64)
    db = make_db(tmp_path, {"a.txt": b"alpha"})
    write_trust(tmp_path / "trust.yml", {})
    report_path = tmp_path / "reproducibility_preflight.json"

    report, errors = rp.run_preflight(
        report_path=report_path,
        container_lock=LOCK,
        container_contract=CONTRACT,
        engine="docker",
        trust_path=tmp_path / "trust.yml",
        requirements_path=requirements_file(tmp_path, db),
        database_manifest_module=dm,
        pin_module=pin,
    )

    assert report is None
    assert any("no trust anchor" in error for error in errors)
    assert not report_path.exists()
