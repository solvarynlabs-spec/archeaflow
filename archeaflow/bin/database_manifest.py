#!/usr/bin/env python3
"""
database_manifest.py — content-integrity validation for a database directory.

Stage 7C.1 recorded database fingerprints as historical observations. Stage
7C.2 added a cached manifest check. Stage 7C.2-A corrects its semantics: the
default path is a **metadata cache hit**, not content-integrity verification,
and ``--deep`` really reads every in-scope file.

Commands
--------
``record``
    Read the database once and write a manifest. Small files (at or below
    ``--content-hash-max-bytes``) are hashed by default; ``--deep`` hashes
    every file. This is the only operation that establishes a new baseline.

``verify``
    Compare the live tree with a recorded manifest. Without ``--deep`` the
    cheap path compares size, ``mtime_ns``, inode and permission bits, and
    re-reads only files whose metadata changed. Files whose metadata is
    unchanged are *not* read: that result is ``METADATA_UNCHANGED_CONTENT_NOT_READ``
    and is a cache hit, never an integrity claim.

    ``--deep`` enumerates every in-scope file, reads and hashes every file
    regardless of size or timestamp, and re-stats each file after reading so a
    concurrent modification is reported as ``UNREADABLE_OR_INCOMPLETE``.

Trust
-----
A manifest describes its own expected checksums. It is data, not a signature,
and it can be edited together with the database. ``--expected-manifest-sha256``
supplies a SHA-256 of the exact manifest bytes from a trust location outside
the database and manifest. When supplied, the manifest digest is checked
before any per-file checksum is trusted. Without it the manifest is
``UNAUTHENTICATED`` and the strongest possible result is
``CONTENT_MATCHES_UNAUTHENTICATED_BASELINE``, never ``CONTENT_VERIFIED``.

Scope
-----
Regular files are in scope, including hidden files, except explicitly reserved
metadata names (see ``RESERVED_METADATA_NAMES``) and the manifest file itself.
Directories are recorded by relative path. Symlinks, FIFOs, sockets and device
nodes are rejected by ``record`` and reported as unsupported by ``verify``;
they are never followed to an external path. Hard-linked paths are recorded as
independent entries.

Concurrent mutation
-------------------
Re-stat checks reduce race risk; they do not defeat an adversary who can write
to the database during verification. A validated read-only snapshot or a
read-only database installation remains the stronger execution guarantee.

Fingerprint compatibility
-------------------------
The per-file fingerprint algorithm is unchanged and remains byte-compatible
with ``fingerprint_database.fingerprint_directory`` **for trees without hidden
files**. Because this manifest now includes hidden files, a tree that contains
hidden files will produce a different fingerprint from the legacy tool. The
legacy tool and all historical R18 values are untouched. The two mechanisms
are not interchangeable: the legacy fingerprint is a comparability record; this
manifest is a validation baseline.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat as stat_module
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

CONTENT_HASH_MAX_BYTES = 8 * 1024 * 1024
ALGORITHM = "archeaflow-manifest-size-sha256"
SCHEMA_ID = "archeaflow-database-manifest"
SCHEMA_VERSION = 2

# Metadata files that are pipeline bookkeeping, not database content. Hidden
# files are otherwise in scope.
RESERVED_METADATA_NAMES = frozenset({".archeaflow_fingerprint.json"})

# Canonical status vocabulary.
CONTENT_VERIFIED = "CONTENT_VERIFIED"
METADATA_UNCHANGED_CONTENT_NOT_READ = "METADATA_UNCHANGED_CONTENT_NOT_READ"
CONTENT_HASHED_NO_BASELINE = "CONTENT_HASHED_NO_BASELINE"
METADATA_CHANGED_CONTENT_MATCHED = "METADATA_CHANGED_CONTENT_MATCHED"
MISMATCH = "MISMATCH"
UNREADABLE_OR_INCOMPLETE = "UNREADABLE_OR_INCOMPLETE"
INVALID_MANIFEST = "INVALID_MANIFEST"
CONTENT_MATCHES_UNAUTHENTICATED_BASELINE = "CONTENT_MATCHES_UNAUTHENTICATED_BASELINE"
NO_MANIFEST = "NO_MANIFEST"

# Backward-compatible aliases. They resolve to the new semantic status so old
# callers still compare equal, while output never claims integrity where
# content was not read.
UNCHANGED_FAST_PATH = METADATA_UNCHANGED_CONTENT_NOT_READ
UNCHANGED_REHASHED = METADATA_CHANGED_CONTENT_MATCHED
CONTENT_VERIFIED_NO_BASELINE = CONTENT_HASHED_NO_BASELINE
CHANGED = MISMATCH
UNVERIFIED_LARGE_CHANGE = UNREADABLE_OR_INCOMPLETE

SUCCESS_STATUSES = frozenset(
    {
        CONTENT_VERIFIED,
        METADATA_UNCHANGED_CONTENT_NOT_READ,
        METADATA_CHANGED_CONTENT_MATCHED,
        CONTENT_HASHED_NO_BASELINE,
        CONTENT_MATCHES_UNAUTHENTICATED_BASELINE,
    }
)

_HEX64 = re.compile(r"^[0-9a-f]{64}$")


class ConcurrentModificationError(RuntimeError):
    """A file changed between the snapshot, the read and the final re-stat."""


class UnsupportedEntryError(ValueError):
    """The tree contains a symlink or special file, which are out of scope."""


# ---------------------------------------------------------------------------
# Hashing
# ---------------------------------------------------------------------------


def hash_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _fields(st: os.stat_result) -> Dict[str, int]:
    return {
        "bytes": st.st_size,
        "mtime_ns": st.st_mtime_ns,
        "inode": st.st_ino,
        "mode": stat_module.S_IMODE(st.st_mode),
    }


def hash_file_stable(path: Path, expected: Optional[Dict[str, int]]) -> str:
    """Hash *path* incrementally, re-stating the descriptor after the read."""
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        before = _fields(os.fstat(handle.fileno()))
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
        after = _fields(os.fstat(handle.fileno()))
    if before != after:
        raise ConcurrentModificationError(f"{path} changed while it was read")
    if expected is not None and after != expected:
        raise ConcurrentModificationError(
            f"{path} metadata changed between snapshot and read"
        )
    return digest.hexdigest()


def _content_digest(
    path: Path, expected: Dict[str, int], hasher: Callable[[Path], str]
) -> str:
    if hasher is hash_file:
        return hash_file_stable(path, expected)
    digest = hasher(path)
    final = _fields(os.lstat(path))
    if final != expected:
        raise ConcurrentModificationError(f"{path} changed while it was read")
    return digest


def sha256_file(path: Path) -> str:
    """SHA-256 of the exact bytes of *path* (used for manifest authentication)."""
    return hash_file(Path(path))


# ---------------------------------------------------------------------------
# Fingerprint (unchanged algorithm)
# ---------------------------------------------------------------------------


def fingerprint_files(entries: List[Dict[str, Any]]) -> str:
    """Same manifest hash as ``fingerprint_database.fingerprint_directory``."""
    manifest = "\n".join(
        f"{entry['file']}\t{entry['bytes']}\t{entry.get('sha256', '-')}"
        for entry in entries
    )
    return hashlib.sha256(manifest.encode()).hexdigest()


# ---------------------------------------------------------------------------
# Directory scan
# ---------------------------------------------------------------------------


def _normalised_exclusions(exclude_paths: Optional[Iterable[Path]]) -> set:
    excluded = set()
    for item in exclude_paths or []:
        try:
            excluded.add(Path(item).expanduser().resolve())
        except OSError:
            excluded.add(Path(item).expanduser())
    return excluded


def _is_excluded(path: Path, excluded: set) -> bool:
    if path.name in RESERVED_METADATA_NAMES:
        return True
    try:
        return path.resolve() in excluded
    except OSError:
        return False


def _scan(
    root: Path, excluded: set
) -> Tuple[Dict[str, Dict[str, int]], List[str], List[str], List[str]]:
    """Enumerate scope without following symlinks.

    Returns ``(files, directories, symlinks, special)`` where ``files`` maps a
    relative POSIX path to size/mtime/inode/mode, and the three lists hold
    relative paths of directories, unsupported symlinks and unsupported
    special files respectively.
    """
    files: Dict[str, Dict[str, int]] = {}
    directories: List[str] = []
    symlinks: List[str] = []
    special: List[str] = []

    for current, dirnames, filenames in os.walk(root, topdown=True, followlinks=False):
        current_path = Path(current)
        kept: List[str] = []
        for name in sorted(dirnames):
            item = current_path / name
            relative = item.relative_to(root).as_posix()
            if os.path.islink(item):
                symlinks.append(relative)
                continue
            if _is_excluded(item, excluded):
                continue
            kept.append(name)
            directories.append(relative)
        dirnames[:] = kept

        for name in sorted(filenames):
            item = current_path / name
            relative = item.relative_to(root).as_posix()
            if _is_excluded(item, excluded):
                continue
            if os.path.islink(item):
                symlinks.append(relative)
                continue
            st = os.lstat(item)
            if stat_module.S_ISREG(st.st_mode):
                files[relative] = _fields(st)
            else:
                special.append(relative)

    directories.sort()
    symlinks.sort()
    special.sort()
    return files, directories, symlinks, special


def _iter_files(path: Path) -> Iterable[Path]:
    """Backward-compatible iterator over in-scope regular files."""
    files, _, _, _ = _scan(Path(path).expanduser(), set())
    for relative in sorted(files):
        yield Path(path) / relative


def stat_snapshot(path: Path) -> Dict[str, Dict[str, int]]:
    """Cheap snapshot: relative name -> size, mtime_ns, inode."""
    files, _, _, _ = _scan(Path(path).expanduser(), set())
    return {
        relative: {
            "bytes": fields["bytes"],
            "mtime_ns": fields["mtime_ns"],
            "inode": fields["inode"],
        }
        for relative, fields in files.items()
    }


# ---------------------------------------------------------------------------
# Record
# ---------------------------------------------------------------------------


def record_manifest(
    path: Path,
    *,
    deep: bool = False,
    content_hash_max_bytes: int = CONTENT_HASH_MAX_BYTES,
    hasher: Callable[[Path], str] = hash_file,
    exclude_paths: Optional[Iterable[Path]] = None,
) -> Dict[str, Any]:
    """Build a new baseline manifest. This is the only routine that sets one."""
    path = Path(path).expanduser()
    if not path.is_dir():
        raise ValueError(f"Not a directory: {path}")

    excluded = _normalised_exclusions(exclude_paths)
    files, directories, symlinks, special = _scan(path, excluded)
    if symlinks or special:
        unsupported = sorted(symlinks + special)
        raise UnsupportedEntryError(
            f"{path} contains unsupported entries (symlinks/special files are "
            f"not followed): {', '.join(unsupported[:10])}"
        )
    if not files:
        raise ValueError(
            f"{path} contains no files. An empty database directory is refused "
            "rather than recorded."
        )

    entries: List[Dict[str, Any]] = []
    total_bytes = 0
    for relative in sorted(files):
        fields = files[relative]
        entry: Dict[str, Any] = {
            "file": relative,
            "bytes": fields["bytes"],
            "mtime_ns": fields["mtime_ns"],
            "inode": fields["inode"],
            "mode": fields["mode"],
        }
        if deep or fields["bytes"] <= content_hash_max_bytes:
            entry["sha256"] = _content_digest(path / relative, fields, hasher)
        entries.append(entry)
        total_bytes += fields["bytes"]

    return {
        "schema": {"id": SCHEMA_ID, "version": SCHEMA_VERSION},
        "path": str(path),
        "recorded_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "algorithm": ALGORITHM,
        "fingerprint": fingerprint_files(entries),
        "file_count": len(entries),
        "total_bytes": total_bytes,
        "content_hashed_below_bytes": content_hash_max_bytes,
        "deep": deep,
        "full_content_hashed": deep,
        "scope": {
            "hidden_files": "INCLUDED",
            "reserved_metadata_names": sorted(RESERVED_METADATA_NAMES),
            "directories": "RECORDED",
            "symlinks": "REJECTED_UNSUPPORTED",
            "special_files": "REJECTED_UNSUPPORTED",
            "permissions": "FILE_MODE_BITS_RECORDED",
            "hard_links": "INDEPENDENT_PATHS",
            "concurrent_mutation": "RE_STAT_CHECKED_NOT_GUARANTEED",
        },
        "directories": directories,
        "files": entries,
    }


# ---------------------------------------------------------------------------
# Manifest validation
# ---------------------------------------------------------------------------


def _normalise_digest(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    text = value.strip().lower()
    if text.startswith("sha256:"):
        text = text[len("sha256:") :]
    return text if _HEX64.match(text) else None


def _safe_target(root: str, relative: str) -> Optional[str]:
    pure = PurePosixPath(relative)
    if pure.is_absolute() or ".." in pure.parts:
        return None
    target = os.path.realpath(os.path.join(root, *pure.parts))
    try:
        if os.path.commonpath([root, target]) != root:
            return None
    except ValueError:
        return None
    return target


def validate_manifest(
    manifest: Any,
    *,
    content_hash_max_bytes: int,
    expected_path: Path,
    allow_relocation: bool = False,
) -> List[str]:
    """Return a list of structural problems; empty means structurally valid."""
    problems: List[str] = []
    if not isinstance(manifest, dict):
        return ["manifest is not a JSON object"]

    schema = manifest.get("schema")
    if not isinstance(schema, dict):
        problems.append("missing schema object")
    else:
        if schema.get("id") != SCHEMA_ID:
            problems.append(f"unexpected schema id {schema.get('id')!r}")
        if schema.get("version") != SCHEMA_VERSION:
            problems.append(
                f"unsupported schema version {schema.get('version')!r}; "
                f"expected {SCHEMA_VERSION}"
            )

    if manifest.get("algorithm") != ALGORITHM:
        problems.append(f"unexpected algorithm {manifest.get('algorithm')!r}")

    if manifest.get("content_hashed_below_bytes") != content_hash_max_bytes:
        problems.append(
            "content hash threshold mismatch: manifest recorded "
            f"{manifest.get('content_hashed_below_bytes')!r}, verification "
            f"requested {content_hash_max_bytes!r}"
        )

    recorded_path = manifest.get("path")
    if not isinstance(recorded_path, str) or not recorded_path:
        problems.append("missing recorded database path")
    elif not allow_relocation:
        if os.path.realpath(recorded_path) != os.path.realpath(str(expected_path)):
            problems.append(
                "database path binding mismatch: manifest recorded "
                f"{recorded_path!r}, verification path is {str(expected_path)!r} "
                "(use --allow-relocation if this is an intentional move)"
            )

    root = os.path.realpath(str(expected_path))
    files = manifest.get("files")
    if not isinstance(files, list):
        problems.append("files is not a list")
        files = []

    if not files:
        problems.append("manifest records no files")
    recorded_count = manifest.get("file_count")
    if not isinstance(recorded_count, int) or recorded_count != len(files):
        problems.append(
            f"file_count mismatch: manifest says {recorded_count!r} but lists "
            f"{len(files)} entries"
        )

    seen = set()
    usable = True
    for index, entry in enumerate(files):
        if not isinstance(entry, dict):
            problems.append(f"file entry {index} is not an object")
            usable = False
            continue
        relative = entry.get("file")
        if not isinstance(relative, str) or not relative:
            problems.append(f"file entry {index} has no valid relative path")
            usable = False
            continue
        pure = PurePosixPath(relative)
        if pure.is_absolute() or ".." in pure.parts:
            problems.append(f"unsafe relative path {relative!r}")
            usable = False
            continue
        if _safe_target(root, relative) is None:
            problems.append(f"path escapes the database root: {relative!r}")
            usable = False
            continue
        if relative in seen:
            problems.append(f"duplicate file path {relative!r}")
            usable = False
            continue
        seen.add(relative)
        if not isinstance(entry.get("bytes"), int) or entry["bytes"] < 0:
            problems.append(f"{relative}: invalid bytes field")
            usable = False
        if not isinstance(entry.get("mtime_ns"), int):
            problems.append(f"{relative}: invalid mtime_ns field")
            usable = False
        if "sha256" in entry:
            digest = entry["sha256"]
            if not isinstance(digest, str) or not _HEX64.match(digest):
                problems.append(f"{relative}: invalid sha256 field")
                usable = False

    directories = manifest.get("directories", [])
    if not isinstance(directories, list):
        problems.append("directories is not a list")
    else:
        for item in directories:
            if not isinstance(item, str) or not item:
                problems.append("invalid directory entry")
                continue
            if PurePosixPath(item).is_absolute() or ".." in PurePosixPath(item).parts:
                problems.append(f"unsafe directory path {item!r}")
            elif _safe_target(root, item) is None:
                problems.append(f"directory escapes the database root: {item!r}")

    recorded_fingerprint = manifest.get("fingerprint")
    if not isinstance(recorded_fingerprint, str) or not _HEX64.match(
        recorded_fingerprint
    ):
        problems.append("missing or invalid top-level fingerprint")
    elif usable:
        recomputed = fingerprint_files(files)
        if recomputed != recorded_fingerprint:
            problems.append(
                "top-level fingerprint does not match the per-file entries "
                "(manifest is internally inconsistent)"
            )

    return problems


# ---------------------------------------------------------------------------
# Verify
# ---------------------------------------------------------------------------


def verify_manifest(
    path: Path,
    manifest: Dict[str, Any],
    *,
    deep: bool = False,
    content_hash_max_bytes: int = CONTENT_HASH_MAX_BYTES,
    hasher: Callable[[Path], str] = hash_file,
    expected_manifest_sha256: Optional[str] = None,
    manifest_sha256: Optional[str] = None,
    allow_relocation: bool = False,
    exclude_paths: Optional[Iterable[Path]] = None,
    require_integrity: bool = False,
) -> Dict[str, Any]:
    """Verify *path* against *manifest*, distinguishing cache hit from integrity."""
    path = Path(path).expanduser()
    if not path.is_dir():
        raise ValueError(f"Not a directory: {path}")

    expected_norm = _normalise_digest(expected_manifest_sha256)
    expected_supplied = expected_manifest_sha256 is not None
    authentication = "UNAUTHENTICATED"
    authentication_failed = False
    if expected_supplied:
        if expected_norm is None:
            authentication = "FAILED"
            authentication_failed = True
        elif manifest_sha256 is None:
            authentication = "FAILED"
            authentication_failed = True
        elif _normalise_digest(manifest_sha256) != expected_norm:
            authentication = "FAILED"
            authentication_failed = True
        else:
            authentication = "AUTHENTICATED"

    base_result: Dict[str, Any] = {
        "path": str(path),
        "manifest_sha256": _normalise_digest(manifest_sha256),
        "expected_manifest_sha256": expected_norm,
        "manifest_authenticated": authentication,
        "deep": deep,
        "full_content_hashed": deep,
        "integrity_required": require_integrity,
        "content_rehashed": False,
        "files_read": [],
        "files_rehashed": [],
        "metadata_changed": [],
        "content_changed": [],
        "content_hashed_without_baseline": [],
        "added": [],
        "removed": [],
        "added_directories": [],
        "removed_directories": [],
        "unverified_large": [],
        "unsupported_entries": [],
        "errors": [],
        "invalid_reasons": [],
        "fingerprint_recorded": (manifest or {}).get("fingerprint")
        if isinstance(manifest, dict)
        else None,
        "fingerprint_current": None,
        "fingerprint_matches": None,
        "fingerprint_comparable": False,
        "files_were_read": False,
        "scan_complete": False,
        "content_verified": False,
    }

    if authentication_failed:
        base_result.update(
            {
                "status": MISMATCH,
                "manifest_authentication_failed": True,
                "invalid_reasons": [
                    "manifest authentication failed: an external expected "
                    "manifest SHA-256 was supplied but the manifest bytes do "
                    "not match it"
                ],
            }
        )
        return base_result

    problems = validate_manifest(
        manifest,
        content_hash_max_bytes=content_hash_max_bytes,
        expected_path=path,
        allow_relocation=allow_relocation,
    )
    if problems:
        base_result.update(
            {"status": INVALID_MANIFEST, "invalid_reasons": problems}
        )
        return base_result

    excluded = _normalised_exclusions(exclude_paths)
    files, directories, symlinks, special = _scan(path, excluded)
    recorded_list = manifest.get("files", [])
    recorded = {entry["file"]: entry for entry in recorded_list}
    recorded_directories = set(manifest.get("directories", []))

    added = sorted(set(files) - set(recorded))
    removed = sorted(set(recorded) - set(files))
    added_directories = sorted(set(directories) - recorded_directories)
    removed_directories = sorted(recorded_directories - set(directories))
    unsupported = sorted(symlinks + special)

    read: List[str] = []
    metadata_changed: List[str] = []
    content_changed: List[str] = []
    no_baseline: List[str] = []
    unverified_large: List[str] = []
    errors: List[str] = []
    entries: List[Dict[str, Any]] = []

    for relative in sorted(files):
        fields = files[relative]
        old = recorded.get(relative)
        entry: Dict[str, Any] = {"file": relative, **fields}

        if old is None:
            # A new file is reported through `added`; it is not mixed into the
            # "previously unverified" no-baseline list.
            if deep or fields["bytes"] <= content_hash_max_bytes:
                try:
                    entry["sha256"] = _content_digest(
                        path / relative, fields, hasher
                    )
                    read.append(relative)
                except (OSError, ConcurrentModificationError) as exc:
                    errors.append(f"{relative}: {exc}")
            else:
                unverified_large.append(relative)
            entries.append(entry)
            continue

        metadata_same = all(
            old.get(key) == fields[key]
            for key in ("bytes", "mtime_ns", "inode", "mode")
        )

        if metadata_same and not deep:
            if "sha256" in old:
                entry["sha256"] = old["sha256"]
            entries.append(entry)
            continue

        if not metadata_same:
            metadata_changed.append(relative)

        if not deep and fields["bytes"] > content_hash_max_bytes:
            unverified_large.append(relative)
            entries.append(entry)
            continue

        try:
            digest = _content_digest(path / relative, fields, hasher)
        except (OSError, ConcurrentModificationError) as exc:
            errors.append(f"{relative}: {exc}")
            entries.append(entry)
            continue

        entry["sha256"] = digest
        read.append(relative)
        old_digest = old.get("sha256")
        if old_digest is None:
            no_baseline.append(relative)
        elif old_digest != digest:
            content_changed.append(relative)
        entries.append(entry)

    fingerprint_comparable = all("sha256" in entry for entry in recorded_list)
    fingerprint_current = fingerprint_files(entries)
    fingerprint_recorded = manifest.get("fingerprint")
    fingerprint_matches: Optional[bool]
    if fingerprint_comparable:
        fingerprint_matches = fingerprint_current == fingerprint_recorded
    else:
        fingerprint_matches = None

    scan_incomplete = bool(unsupported or errors or unverified_large)
    mismatch = bool(
        content_changed
        or added
        or removed
        or added_directories
        or removed_directories
    )

    if mismatch:
        status = MISMATCH
    elif scan_incomplete:
        status = UNREADABLE_OR_INCOMPLETE
    elif no_baseline:
        status = CONTENT_HASHED_NO_BASELINE
    elif deep and not read:
        # Defensive: an empty in-scope tree cannot reach here (record refuses),
        # but do not claim verification if nothing was read.
        status = UNREADABLE_OR_INCOMPLETE
    elif deep:
        status = (
            METADATA_CHANGED_CONTENT_MATCHED
            if metadata_changed
            else CONTENT_VERIFIED
        )
    elif read:
        status = METADATA_CHANGED_CONTENT_MATCHED
    else:
        status = METADATA_UNCHANGED_CONTENT_NOT_READ

    if status in SUCCESS_STATUSES and fingerprint_comparable and not fingerprint_matches:
        status = MISMATCH
        errors.append(
            "top-level fingerprint mismatch against the current tree"
        )

    if status == CONTENT_VERIFIED and authentication != "AUTHENTICATED":
        status = CONTENT_MATCHES_UNAUTHENTICATED_BASELINE

    base_result.update(
        {
            "status": status,
            "fingerprint_current": fingerprint_current,
            "fingerprint_matches": fingerprint_matches,
            "fingerprint_comparable": fingerprint_comparable,
            "content_rehashed": bool(read),
            "files_read": read,
            "files_rehashed": read,
            "metadata_changed": metadata_changed,
            "content_changed": content_changed,
            "content_hashed_without_baseline": no_baseline,
            "added": added,
            "removed": removed,
            "added_directories": added_directories,
            "removed_directories": removed_directories,
            "unverified_large": unverified_large,
            "unsupported_entries": unsupported,
            "errors": errors,
            "files_were_read": bool(read),
            "scan_complete": not scan_incomplete,
            "content_verified": status == CONTENT_VERIFIED,
        }
    )
    return base_result


def exit_code_for(result: Dict[str, Any], *, require_integrity: bool = False) -> int:
    """Exit-code contract: 0 success (non-integrity mode), 1 failure, 2 no manifest."""
    status = result.get("status")
    if status == NO_MANIFEST:
        return 2
    if require_integrity:
        return (
            0
            if status == CONTENT_VERIFIED
            and result.get("manifest_authenticated") == "AUTHENTICATED"
            else 1
        )
    return 0 if status in SUCCESS_STATUSES else 1


# ---------------------------------------------------------------------------
# Persistence
# ---------------------------------------------------------------------------


def manifest_cache_key(path: Path) -> str:
    real = str(Path(path).expanduser().resolve())
    return hashlib.sha256(real.encode()).hexdigest()[:32]


def cache_path_for(path: Path, cache_dir: Path) -> Path:
    return Path(cache_dir).expanduser() / f"{manifest_cache_key(path)}.json"


def write_manifest(manifest: Dict[str, Any], destination: Path) -> None:
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(
        prefix=destination.name + ".", suffix=".tmp", dir=str(destination.parent)
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(manifest, handle, indent=2, sort_keys=False)
            handle.write("\n")
        os.replace(temporary, destination)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def read_manifest(source: Path) -> Dict[str, Any]:
    return json.loads(Path(source).read_text(encoding="utf-8"))


def _default_cache_dir() -> Path:
    base = os.environ.get("XDG_CACHE_HOME")
    if base:
        return Path(base) / "archeaflow" / "database_manifests"
    return Path.home() / ".cache" / "archeaflow" / "database_manifests"


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def main(argv: Optional[Iterable[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = parser.add_subparsers(dest="command", required=True)

    record_parser = sub.add_parser("record", help="record a new baseline manifest")
    record_parser.add_argument("--path", required=True, help="database directory")
    record_parser.add_argument("--cache-dir", default=str(_default_cache_dir()))
    record_parser.add_argument(
        "--output", "-o", default=None, help="write here instead of the cache"
    )
    record_parser.add_argument(
        "--deep", action="store_true", help="hash every file, including large ones"
    )
    record_parser.add_argument(
        "--content-hash-max-bytes", type=int, default=CONTENT_HASH_MAX_BYTES
    )

    verify_parser = sub.add_parser("verify", help="verify against a manifest")
    verify_parser.add_argument("--path", required=True, help="database directory")
    verify_parser.add_argument(
        "--manifest", default=None, help="manifest file; default is the cache entry"
    )
    verify_parser.add_argument("--cache-dir", default=str(_default_cache_dir()))
    verify_parser.add_argument(
        "--deep",
        action="store_true",
        help="read and hash every in-scope file, regardless of metadata",
    )
    verify_parser.add_argument(
        "--update",
        action="store_true",
        help="explicitly refresh the baseline after a successful read",
    )
    verify_parser.add_argument(
        "--content-hash-max-bytes", type=int, default=CONTENT_HASH_MAX_BYTES
    )
    verify_parser.add_argument(
        "--expected-manifest-sha256",
        default=None,
        help="trusted SHA-256 of the exact manifest bytes (sha256: prefix allowed)",
    )
    verify_parser.add_argument(
        "--require-integrity",
        action="store_true",
        help="exit nonzero unless content was verified against an authenticated baseline",
    )
    verify_parser.add_argument(
        "--allow-relocation",
        action="store_true",
        help="accept a manifest recorded for a different absolute database path",
    )

    args = parser.parse_args(list(argv) if argv is not None else None)

    if args.command == "record":
        destination = (
            Path(args.output)
            if args.output
            else cache_path_for(Path(args.path), Path(args.cache_dir))
        )
        try:
            manifest = record_manifest(
                Path(args.path),
                deep=args.deep,
                content_hash_max_bytes=args.content_hash_max_bytes,
                exclude_paths=[destination],
            )
        except (OSError, ValueError, RuntimeError) as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1
        write_manifest(manifest, destination)
        print(
            json.dumps(
                {
                    "status": "RECORDED",
                    "manifest": str(destination),
                    "manifest_sha256": sha256_file(destination),
                    "fingerprint": manifest["fingerprint"],
                    "file_count": manifest["file_count"],
                    "total_bytes": manifest["total_bytes"],
                    "deep": manifest["deep"],
                    "trust_note": (
                        "Place manifest_sha256 in a trust location outside the "
                        "database and manifest, then pass it to verify with "
                        "--expected-manifest-sha256."
                    ),
                },
                indent=2,
                sort_keys=True,
            )
        )
        return 0

    manifest_path = (
        Path(args.manifest)
        if args.manifest
        else cache_path_for(Path(args.path), Path(args.cache_dir))
    )
    if not manifest_path.exists():
        print(
            json.dumps(
                {
                    "status": NO_MANIFEST,
                    "manifest": str(manifest_path),
                    "path": args.path,
                },
                indent=2,
                sort_keys=True,
            )
        )
        return 2

    try:
        raw = manifest_path.read_bytes()
        manifest = json.loads(raw)
        result = verify_manifest(
            Path(args.path),
            manifest,
            deep=args.deep,
            content_hash_max_bytes=args.content_hash_max_bytes,
            expected_manifest_sha256=args.expected_manifest_sha256,
            manifest_sha256=hashlib.sha256(raw).hexdigest(),
            allow_relocation=args.allow_relocation,
            exclude_paths=[manifest_path],
            require_integrity=args.require_integrity,
        )
    except (OSError, ValueError, RuntimeError, json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    if args.update:
        if result["status"] in SUCCESS_STATUSES:
            refreshed = record_manifest(
                Path(args.path),
                deep=args.deep,
                content_hash_max_bytes=args.content_hash_max_bytes,
                exclude_paths=[manifest_path],
            )
            write_manifest(refreshed, manifest_path)
            result["cache_updated"] = True
            result["updated_manifest_sha256"] = sha256_file(manifest_path)
        else:
            result["cache_updated"] = False
            result["update_refused"] = (
                "baseline not updated: verification did not succeed"
            )
    else:
        result["cache_updated"] = False

    result["exit_code"] = exit_code_for(
        result, require_integrity=args.require_integrity
    )
    print(json.dumps(result, indent=2, sort_keys=True))
    return result["exit_code"]


if __name__ == "__main__":
    sys.exit(main())
