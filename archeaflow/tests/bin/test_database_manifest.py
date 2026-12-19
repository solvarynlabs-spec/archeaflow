"""Tests for bin/database_manifest.py (Stage 7C.2-A).

The property that matters: a metadata cache hit must never be presented as
content-integrity verification, ``--deep`` must actually read every in-scope
file, and a separately supplied manifest digest must defeat a database+manifest
rewrite.
"""

from __future__ import annotations

import json
import os
import stat as stat_module
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "bin"))

import database_manifest as dm  # noqa: E402
import fingerprint_database as fd  # noqa: E402


def make_db(root: Path, files: dict[str, bytes]) -> Path:
    db = root / "db"
    db.mkdir()
    for name, content in files.items():
        target = db / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
    return db


def force_mtime(path: Path, nanoseconds: int) -> None:
    st = path.stat()
    os.utime(path, ns=(st.st_atime_ns, nanoseconds))


def record_to_file(db: Path, destination: Path, **kwargs) -> Path:
    manifest = dm.record_manifest(db, **kwargs)
    dm.write_manifest(manifest, destination)
    return destination


def load(path: Path) -> dict:
    return json.loads(path.read_text())


def run(capsys, argv: list[str]) -> tuple[int, dict]:
    code = dm.main(argv)
    captured = capsys.readouterr()
    payload = json.loads(captured.out) if captured.out.strip() else {}
    return code, payload


# ---------------------------------------------------------------------------
# Fingerprint compatibility
# ---------------------------------------------------------------------------


def test_fresh_manifest_matches_existing_fingerprint_algorithm(tmp_path):
    db = make_db(tmp_path, {"a.txt": b"alpha", "nested/b.bin": b"beta"})
    manifest = dm.record_manifest(db)
    reference = fd.fingerprint_directory(db)
    assert manifest["fingerprint"] == reference["fingerprint"]
    assert manifest["file_count"] == reference["file_count"]
    assert manifest["total_bytes"] == reference["total_bytes"]


def test_hidden_files_change_manifest_fingerprint_vs_legacy(tmp_path):
    db = make_db(tmp_path, {"a.txt": b"alpha", ".hidden": b"secret"})
    manifest = dm.record_manifest(db)
    assert ".hidden" in [entry["file"] for entry in manifest["files"]]
    # The legacy tool excludes dotfiles; this manifest includes them.
    assert manifest["fingerprint"] != fd.fingerprint_directory(db)["fingerprint"]


# ---------------------------------------------------------------------------
# Fast path is a cache hit, not integrity
# ---------------------------------------------------------------------------


def test_unchanged_tree_is_metadata_cache_hit_not_integrity(tmp_path):
    db = make_db(tmp_path, {"a.txt": b"alpha", "b.txt": b"beta"})
    manifest = dm.record_manifest(db)

    def refuse(_path):
        raise AssertionError("fast path must not read file content")

    result = dm.verify_manifest(db, manifest, hasher=refuse)
    assert result["status"] == dm.METADATA_UNCHANGED_CONTENT_NOT_READ
    assert result["content_verified"] is False
    assert result["content_rehashed"] is False
    assert result["files_read"] == []
    assert result["fingerprint_matches"] is True


def test_deep_reads_every_file_even_when_metadata_is_unchanged(tmp_path):
    db = make_db(tmp_path, {"a.txt": b"alpha", "b.txt": b"beta"})
    manifest = dm.record_manifest(db, deep=True)
    read: list[str] = []

    def counting(path):
        read.append(path.name)
        return dm.hash_file(path)

    result = dm.verify_manifest(db, manifest, deep=True, hasher=counting)
    assert sorted(read) == ["a.txt", "b.txt"]
    assert result["status"] == dm.CONTENT_MATCHES_UNAUTHENTICATED_BASELINE
    assert result["content_verified"] is False  # unauthenticated baseline


# ---------------------------------------------------------------------------
# Same-size mutation, with and without mtime restoration
# ---------------------------------------------------------------------------


def test_same_size_mutation_with_changed_mtime_is_mismatch(tmp_path):
    db = make_db(tmp_path, {"a.txt": b"AAAA"})
    manifest = dm.record_manifest(db)

    target = db / "a.txt"
    target.write_bytes(b"BBBB")
    force_mtime(target, target.stat().st_mtime_ns + 1_000_000)

    result = dm.verify_manifest(db, manifest)
    assert result["status"] == dm.MISMATCH
    assert result["content_changed"] == ["a.txt"]


def test_restored_mtime_hides_change_from_fast_path(tmp_path):
    db = make_db(tmp_path, {"a.txt": b"AAAA"})
    manifest = dm.record_manifest(db)
    target = db / "a.txt"
    original = target.stat().st_mtime_ns

    target.write_bytes(b"BBBB")
    force_mtime(target, original)

    result = dm.verify_manifest(db, manifest)
    assert result["status"] == dm.METADATA_UNCHANGED_CONTENT_NOT_READ
    assert result["content_changed"] == []
    assert result["content_verified"] is False


def test_deep_detects_same_size_mutation_with_restored_mtime(tmp_path):
    db = make_db(tmp_path, {"a.txt": b"AAAA"})
    manifest = dm.record_manifest(db, deep=True)
    target = db / "a.txt"
    original = target.stat().st_mtime_ns

    target.write_bytes(b"BBBB")
    force_mtime(target, original)

    result = dm.verify_manifest(db, manifest, deep=True)
    assert result["status"] == dm.MISMATCH
    assert result["content_changed"] == ["a.txt"]


# ---------------------------------------------------------------------------
# Large files and shallow baselines
# ---------------------------------------------------------------------------


def test_large_changed_file_shallow_is_incomplete_and_deep_has_no_baseline(tmp_path):
    db = make_db(tmp_path, {"big.bin": b"x" * 32, "small.txt": b"s"})
    manifest = dm.record_manifest(db, content_hash_max_bytes=8)
    entries = {entry["file"]: entry for entry in manifest["files"]}
    assert "sha256" not in entries["big.bin"]
    assert "sha256" in entries["small.txt"]

    target = db / "big.bin"
    force_mtime(target, target.stat().st_mtime_ns + 1_000_000)

    shallow = dm.verify_manifest(db, manifest, content_hash_max_bytes=8)
    assert shallow["status"] == dm.UNREADABLE_OR_INCOMPLETE
    assert shallow["unverified_large"] == ["big.bin"]
    assert shallow["content_rehashed"] is False

    deep = dm.verify_manifest(
        db, manifest, deep=True, content_hash_max_bytes=8
    )
    assert deep["status"] == dm.CONTENT_HASHED_NO_BASELINE
    assert deep["content_hashed_without_baseline"] == ["big.bin"]
    assert deep["fingerprint_comparable"] is False
    assert deep["content_verified"] is False


def test_large_unchanged_file_deep_hashes_without_historical_baseline(tmp_path):
    db = make_db(tmp_path, {"big.bin": b"x" * 32})
    manifest = dm.record_manifest(db, content_hash_max_bytes=8)
    result = dm.verify_manifest(
        db, manifest, deep=True, content_hash_max_bytes=8
    )
    assert result["status"] == dm.CONTENT_HASHED_NO_BASELINE
    assert result["files_read"] == ["big.bin"]
    assert result["content_verified"] is False


def test_metadata_change_with_unchanged_content_is_matched(tmp_path):
    db = make_db(tmp_path, {"a.txt": b"alpha"})
    manifest = dm.record_manifest(db)
    target = db / "a.txt"
    force_mtime(target, target.stat().st_mtime_ns + 1_000_000)

    result = dm.verify_manifest(db, manifest)
    assert result["status"] == dm.METADATA_CHANGED_CONTENT_MATCHED
    assert result["metadata_changed"] == ["a.txt"]
    assert result["content_changed"] == []
    assert result["fingerprint_matches"] is True


def test_inode_replacement_with_same_size_and_mtime_is_detected(tmp_path):
    db = make_db(tmp_path, {"a.txt": b"alpha"})
    manifest = dm.record_manifest(db)
    target = db / "a.txt"
    original = target.stat()

    replacement = db / ".staging"
    replacement.write_bytes(target.read_bytes())
    os.chmod(replacement, stat_module.S_IMODE(original.st_mode))
    os.utime(
        replacement, ns=(original.st_atime_ns, original.st_mtime_ns)
    )
    os.replace(replacement, target)

    result = dm.verify_manifest(db, manifest)
    assert "a.txt" in result["metadata_changed"]
    assert result["status"] == dm.METADATA_CHANGED_CONTENT_MATCHED


# ---------------------------------------------------------------------------
# Added / removed / renamed / hidden / directories
# ---------------------------------------------------------------------------


def test_added_file_is_mismatch_and_not_in_no_baseline_list(tmp_path):
    db = make_db(tmp_path, {"a.txt": b"alpha"})
    manifest = dm.record_manifest(db)
    (db / "c.txt").write_bytes(b"gamma")

    result = dm.verify_manifest(db, manifest)
    assert result["status"] == dm.MISMATCH
    assert result["added"] == ["c.txt"]
    assert result["content_hashed_without_baseline"] == []


def test_removed_file_is_mismatch(tmp_path):
    db = make_db(tmp_path, {"a.txt": b"alpha", "b.txt": b"beta"})
    manifest = dm.record_manifest(db)
    (db / "b.txt").unlink()

    result = dm.verify_manifest(db, manifest)
    assert result["status"] == dm.MISMATCH
    assert result["removed"] == ["b.txt"]


def test_rename_is_reported_as_added_plus_removed(tmp_path):
    db = make_db(tmp_path, {"a.txt": b"alpha"})
    manifest = dm.record_manifest(db)
    (db / "a.txt").rename(db / "renamed.txt")

    result = dm.verify_manifest(db, manifest)
    assert result["status"] == dm.MISMATCH
    assert result["added"] == ["renamed.txt"]
    assert result["removed"] == ["a.txt"]


def test_hidden_file_added_after_record_is_mismatch(tmp_path):
    db = make_db(tmp_path, {"a.txt": b"alpha"})
    manifest = dm.record_manifest(db)
    (db / ".secret").write_bytes(b"payload")

    result = dm.verify_manifest(db, manifest)
    assert result["status"] == dm.MISMATCH
    assert result["added"] == [".secret"]


def test_reserved_metadata_file_is_excluded(tmp_path):
    db = make_db(tmp_path, {"a.txt": b"alpha", ".archeaflow_fingerprint.json": b"{}"})
    manifest = dm.record_manifest(db)
    assert [entry["file"] for entry in manifest["files"]] == ["a.txt"]


def test_empty_directory_added_and_removed_are_mismatch(tmp_path):
    db = make_db(tmp_path, {"a.txt": b"alpha"})
    manifest = dm.record_manifest(db)

    (db / "emptydir").mkdir()
    added = dm.verify_manifest(db, manifest)
    assert added["status"] == dm.MISMATCH
    assert added["added_directories"] == ["emptydir"]

    (db / "emptydir").rmdir()
    (db / "gone").mkdir()
    manifest2 = dm.record_manifest(db)
    (db / "gone").rmdir()
    removed = dm.verify_manifest(db, manifest2)
    assert removed["status"] == dm.MISMATCH
    assert removed["removed_directories"] == ["gone"]


# ---------------------------------------------------------------------------
# Symlinks and special files
# ---------------------------------------------------------------------------


def test_record_rejects_symlink(tmp_path):
    db = make_db(tmp_path, {"a.txt": b"alpha"})
    os.symlink(db / "a.txt", db / "link")
    with pytest.raises(dm.UnsupportedEntryError):
        dm.record_manifest(db)


def test_symlink_added_after_record_is_unsupported(tmp_path):
    db = make_db(tmp_path, {"a.txt": b"alpha"})
    manifest = dm.record_manifest(db)
    os.symlink("a.txt", db / "link")

    result = dm.verify_manifest(db, manifest)
    assert result["status"] == dm.UNREADABLE_OR_INCOMPLETE
    assert result["unsupported_entries"] == ["link"]
    assert result["content_verified"] is False


def test_special_file_added_after_record_is_unsupported(tmp_path):
    db = make_db(tmp_path, {"a.txt": b"alpha"})
    manifest = dm.record_manifest(db)
    try:
        os.mkfifo(db / "pipe")
    except (AttributeError, OSError) as exc:  # pragma: no cover - platform
        pytest.skip(f"FIFO unsupported on this platform: {exc}")
    try:
        result = dm.verify_manifest(db, manifest)
        assert result["status"] == dm.UNREADABLE_OR_INCOMPLETE
        assert result["unsupported_entries"] == ["pipe"]
    finally:
        (db / "pipe").unlink()


def test_record_rejects_special_file(tmp_path):
    db = make_db(tmp_path, {"a.txt": b"alpha"})
    try:
        os.mkfifo(db / "pipe")
    except (AttributeError, OSError) as exc:  # pragma: no cover - platform
        pytest.skip(f"FIFO unsupported on this platform: {exc}")
    try:
        with pytest.raises(dm.UnsupportedEntryError):
            dm.record_manifest(db)
    finally:
        (db / "pipe").unlink()


# ---------------------------------------------------------------------------
# Read failures and concurrent mutation
# ---------------------------------------------------------------------------


def test_unreadable_file_is_incomplete(tmp_path):
    db = make_db(tmp_path, {"a.txt": b"alpha"})
    manifest = dm.record_manifest(db, deep=True)
    target = db / "a.txt"
    original_mode = stat_module.S_IMODE(target.stat().st_mode)
    os.chmod(target, 0o000)
    try:
        if os.access(target, os.R_OK):  # pragma: no cover - e.g. running as root
            pytest.skip("cannot make a file unreadable in this environment")
        result = dm.verify_manifest(db, manifest, deep=True)
        assert result["status"] == dm.UNREADABLE_OR_INCOMPLETE
        assert result["errors"]
    finally:
        os.chmod(target, original_mode)


def test_file_changed_during_hash_is_incomplete(tmp_path):
    db = make_db(tmp_path, {"a.txt": b"AAAA"})
    manifest = dm.record_manifest(db, deep=True)

    def mutating(path):
        digest = dm.hash_file(path)
        path.write_bytes(b"BBBB")
        return digest

    result = dm.verify_manifest(db, manifest, deep=True, hasher=mutating)
    assert result["status"] == dm.UNREADABLE_OR_INCOMPLETE
    assert result["errors"]


# ---------------------------------------------------------------------------
# Manifest validation
# ---------------------------------------------------------------------------


def _valid_manifest(tmp_path: Path) -> tuple[Path, dict, Path]:
    db = make_db(tmp_path, {"a.txt": b"alpha"})
    manifest = dm.record_manifest(db)
    return db, manifest, tmp_path / "manifest.json"


def test_schema_version_mismatch_is_invalid(tmp_path):
    db, manifest, _ = _valid_manifest(tmp_path)
    manifest["schema"]["version"] = 1
    result = dm.verify_manifest(db, manifest)
    assert result["status"] == dm.INVALID_MANIFEST
    assert any("schema version" in reason for reason in result["invalid_reasons"])


def test_algorithm_mismatch_is_invalid(tmp_path):
    db, manifest, _ = _valid_manifest(tmp_path)
    manifest["algorithm"] = "something-else"
    result = dm.verify_manifest(db, manifest)
    assert result["status"] == dm.INVALID_MANIFEST


def test_threshold_mismatch_is_invalid(tmp_path):
    db = make_db(tmp_path, {"a.txt": b"alpha"})
    manifest = dm.record_manifest(db, content_hash_max_bytes=8)
    result = dm.verify_manifest(db, manifest)  # default threshold
    assert result["status"] == dm.INVALID_MANIFEST
    assert any("threshold" in reason for reason in result["invalid_reasons"])


def test_path_binding_mismatch_is_invalid_and_relocation_can_be_allowed(tmp_path):
    db, manifest, _ = _valid_manifest(tmp_path)
    manifest["path"] = str(tmp_path / "elsewhere")
    blocked = dm.verify_manifest(db, manifest)
    assert blocked["status"] == dm.INVALID_MANIFEST
    allowed = dm.verify_manifest(db, manifest, allow_relocation=True)
    assert allowed["status"] == dm.METADATA_UNCHANGED_CONTENT_NOT_READ


def test_path_traversal_is_rejected(tmp_path):
    db, manifest, _ = _valid_manifest(tmp_path)
    manifest["files"].append(
        {"file": "../evil", "bytes": 1, "mtime_ns": 1, "inode": 1, "mode": 33188}
    )
    manifest["fingerprint"] = dm.fingerprint_files(manifest["files"])
    result = dm.verify_manifest(db, manifest)
    assert result["status"] == dm.INVALID_MANIFEST
    assert any("unsafe" in reason for reason in result["invalid_reasons"])


def test_duplicate_path_is_rejected(tmp_path):
    db, manifest, _ = _valid_manifest(tmp_path)
    manifest["files"].append(dict(manifest["files"][0]))
    manifest["fingerprint"] = dm.fingerprint_files(manifest["files"])
    result = dm.verify_manifest(db, manifest)
    assert result["status"] == dm.INVALID_MANIFEST
    assert any("duplicate" in reason for reason in result["invalid_reasons"])


def test_corrupt_top_level_fingerprint_is_invalid(tmp_path):
    db, manifest, _ = _valid_manifest(tmp_path)
    manifest["fingerprint"] = "0" * 64
    result = dm.verify_manifest(db, manifest)
    assert result["status"] == dm.INVALID_MANIFEST
    assert any("fingerprint" in reason for reason in result["invalid_reasons"])


# ---------------------------------------------------------------------------
# Trusted baseline
# ---------------------------------------------------------------------------


def test_deep_authenticated_verification_is_content_verified(tmp_path, capsys):
    db = make_db(tmp_path, {"a.txt": b"alpha", "b.txt": b"beta"})
    manifest_path = tmp_path / "manifest.json"
    record_to_file(db, manifest_path, deep=True)
    expected = dm.sha256_file(manifest_path)

    code, payload = run(
        capsys,
        [
            "verify",
            "--path",
            str(db),
            "--manifest",
            str(manifest_path),
            "--deep",
            "--expected-manifest-sha256",
            expected,
            "--require-integrity",
        ],
    )
    assert code == 0
    assert payload["status"] == dm.CONTENT_VERIFIED
    assert payload["manifest_authenticated"] == "AUTHENTICATED"
    assert payload["content_verified"] is True


def test_tampered_manifest_only_is_detected_by_deep(tmp_path):
    db = make_db(tmp_path, {"a.txt": b"alpha"})
    manifest_path = tmp_path / "manifest.json"
    record_to_file(db, manifest_path, deep=True)

    manifest = load(manifest_path)
    for entry in manifest["files"]:
        if entry["file"] == "a.txt":
            entry["sha256"] = "0" * 64
    manifest["fingerprint"] = dm.fingerprint_files(manifest["files"])
    dm.write_manifest(manifest, manifest_path)

    # The manifest is internally consistent, so structure validation passes;
    # deep verification catches the forged per-file digest by reading the file.
    result = dm.verify_manifest(
        db, manifest, deep=True, manifest_sha256=dm.sha256_file(manifest_path)
    )
    assert result["status"] == dm.MISMATCH
    assert result["content_changed"] == ["a.txt"]


def test_self_consistent_tamper_is_unauthenticated_not_verified(tmp_path, capsys):
    db = make_db(tmp_path, {"a.txt": b"AAAA"})
    manifest_path = tmp_path / "manifest.json"
    record_to_file(db, manifest_path, deep=True)

    target = db / "a.txt"
    original = target.stat().st_mtime_ns
    target.write_bytes(b"BBBB")
    force_mtime(target, original)

    manifest = load(manifest_path)
    new_digest = dm.hash_file(target)
    for entry in manifest["files"]:
        if entry["file"] == "a.txt":
            entry["sha256"] = new_digest
    manifest["fingerprint"] = dm.fingerprint_files(manifest["files"])
    dm.write_manifest(manifest, manifest_path)

    code, payload = run(
        capsys,
        ["verify", "--path", str(db), "--manifest", str(manifest_path), "--deep"],
    )
    assert code == 0
    assert payload["status"] == dm.CONTENT_MATCHES_UNAUTHENTICATED_BASELINE
    assert payload["content_verified"] is False


def test_self_consistent_tamper_fails_with_expected_digest(tmp_path, capsys):
    db = make_db(tmp_path, {"a.txt": b"AAAA"})
    manifest_path = tmp_path / "manifest.json"
    record_to_file(db, manifest_path, deep=True)
    expected = dm.sha256_file(manifest_path)

    target = db / "a.txt"
    original = target.stat().st_mtime_ns
    target.write_bytes(b"BBBB")
    force_mtime(target, original)

    manifest = load(manifest_path)
    new_digest = dm.hash_file(target)
    for entry in manifest["files"]:
        if entry["file"] == "a.txt":
            entry["sha256"] = new_digest
    manifest["fingerprint"] = dm.fingerprint_files(manifest["files"])
    dm.write_manifest(manifest, manifest_path)

    code, payload = run(
        capsys,
        [
            "verify",
            "--path",
            str(db),
            "--manifest",
            str(manifest_path),
            "--deep",
            "--expected-manifest-sha256",
            expected,
            "--require-integrity",
        ],
    )
    assert code == 1
    assert payload["status"] == dm.MISMATCH
    assert payload["manifest_authentication_failed"] is True


def test_require_integrity_fails_without_expected_digest(tmp_path, capsys):
    db = make_db(tmp_path, {"a.txt": b"alpha"})
    manifest_path = tmp_path / "manifest.json"
    record_to_file(db, manifest_path, deep=True)

    code, payload = run(
        capsys,
        [
            "verify",
            "--path",
            str(db),
            "--manifest",
            str(manifest_path),
            "--deep",
            "--require-integrity",
        ],
    )
    assert code == 1
    assert payload["status"] == dm.CONTENT_MATCHES_UNAUTHENTICATED_BASELINE
    assert payload["content_verified"] is False


# ---------------------------------------------------------------------------
# Update semantics and exit codes
# ---------------------------------------------------------------------------


def test_record_reports_manifest_sha256(tmp_path, capsys):
    db = make_db(tmp_path, {"a.txt": b"alpha"})
    manifest_path = tmp_path / "manifest.json"
    code, payload = run(
        capsys,
        ["record", "--path", str(db), "--output", str(manifest_path)],
    )
    assert code == 0
    assert payload["manifest_sha256"] == dm.sha256_file(manifest_path)


def test_ordinary_verify_does_not_update_the_baseline(tmp_path, capsys):
    db = make_db(tmp_path, {"a.txt": b"alpha"})
    manifest_path = tmp_path / "manifest.json"
    record_to_file(db, manifest_path)
    before = manifest_path.read_bytes()

    force_mtime(db / "a.txt", (db / "a.txt").stat().st_mtime_ns + 1_000_000)
    code, payload = run(
        capsys,
        ["verify", "--path", str(db), "--manifest", str(manifest_path)],
    )
    assert code == 0
    assert payload["cache_updated"] is False
    assert manifest_path.read_bytes() == before


def test_update_is_refused_on_mismatch(tmp_path, capsys):
    db = make_db(tmp_path, {"a.txt": b"alpha"})
    manifest_path = tmp_path / "manifest.json"
    record_to_file(db, manifest_path)
    before = manifest_path.read_bytes()

    (db / "a.txt").write_bytes(b"ALPHA")
    code, payload = run(
        capsys,
        ["verify", "--path", str(db), "--manifest", str(manifest_path), "--update"],
    )
    assert code == 1
    assert payload["cache_updated"] is False
    assert "update_refused" in payload
    assert manifest_path.read_bytes() == before


def test_update_refreshes_metadata_only_change(tmp_path, capsys):
    db = make_db(tmp_path, {"a.txt": b"alpha"})
    manifest_path = tmp_path / "manifest.json"
    record_to_file(db, manifest_path)

    force_mtime(db / "a.txt", (db / "a.txt").stat().st_mtime_ns + 1_000_000)
    code, payload = run(
        capsys,
        ["verify", "--path", str(db), "--manifest", str(manifest_path), "--update"],
    )
    assert code == 0
    assert payload["cache_updated"] is True
    assert "updated_manifest_sha256" in payload
    assert load(manifest_path)["fingerprint"] == payload["fingerprint_recorded"]


def test_exit_codes(tmp_path, capsys):
    db = make_db(tmp_path, {"a.txt": b"alpha"})
    cache = tmp_path / "cache"

    missing, payload = run(
        capsys, ["verify", "--path", str(db), "--cache-dir", str(cache)]
    )
    assert missing == 2
    assert payload["status"] == dm.NO_MANIFEST

    assert dm.main(["record", "--path", str(db), "--cache-dir", str(cache)]) == 0
    capsys.readouterr()

    success, payload = run(
        capsys, ["verify", "--path", str(db), "--cache-dir", str(cache)]
    )
    assert success == 0
    assert payload["status"] == dm.METADATA_UNCHANGED_CONTENT_NOT_READ

    (db / "a.txt").write_bytes(b"ALPHA")
    failure, payload = run(
        capsys, ["verify", "--path", str(db), "--cache-dir", str(cache)]
    )
    assert failure == 1
    assert payload["status"] == dm.MISMATCH


# ---------------------------------------------------------------------------
# Persistence
# ---------------------------------------------------------------------------


def test_cache_round_trip_and_missing_manifest(tmp_path):
    db = make_db(tmp_path, {"a.txt": b"alpha"})
    cache = tmp_path / "cache"
    manifest_path = dm.cache_path_for(db, cache)

    missing = dm.main(["verify", "--path", str(db), "--cache-dir", str(cache)])
    assert missing == 2

    assert dm.main(["record", "--path", str(db), "--cache-dir", str(cache)]) == 0
    assert manifest_path.exists()
    stored = json.loads(manifest_path.read_text())
    assert stored["schema"]["id"] == dm.SCHEMA_ID
    assert stored["schema"]["version"] == dm.SCHEMA_VERSION

    assert dm.main(["verify", "--path", str(db), "--cache-dir", str(cache)]) == 0


def test_manifest_is_excluded_from_its_own_snapshot(tmp_path):
    db = make_db(tmp_path, {"a.txt": b"alpha"})
    destination = db / "manifest.json"
    destination.write_text("{}")

    manifest = dm.record_manifest(db, exclude_paths=[destination])
    assert [entry["file"] for entry in manifest["files"]] == ["a.txt"]


def test_manifest_write_is_atomic_and_deterministic(tmp_path):
    db = make_db(tmp_path, {"b.txt": b"beta", "a.txt": b"alpha"})
    first = dm.record_manifest(db)
    second = dm.record_manifest(db)
    first.pop("recorded_at")
    second.pop("recorded_at")
    assert first == second

    destination = tmp_path / "out" / "manifest.json"
    dm.write_manifest(first, destination)
    assert json.loads(destination.read_text()) == first
    assert list(destination.parent.glob("*.tmp")) == []


def test_empty_directory_is_refused(tmp_path):
    db = tmp_path / "empty"
    db.mkdir()
    with pytest.raises(ValueError, match="contains no files"):
        dm.record_manifest(db)
