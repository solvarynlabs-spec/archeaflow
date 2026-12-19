#!/usr/bin/env python3
"""
fingerprint_database.py — record which reference database a run used.

Reference databases are staged manually and most ship no version file. dbCAN's
directory, for instance, contains CAZy.dmnd, dbCAN.hmm, dbCAN-sub.hmm and the
rest, and nothing that states a release. So "which dbCAN database produced this
table?" is currently unanswerable from the data — which is the question a
reviewer asks first when two result sets disagree.

This does not invent a version. It records a FINGERPRINT: a deterministic hash
over the sorted `filename size` manifest of the directory. That is weaker than a
release number and stronger than nothing:

    it answers      "was this the same database as that run?"
    it cannot answer "which upstream release was this?"

Both statements go in the output, so the distinction survives into the record.

Why size rather than content
----------------------------
Hashing content means reading ~5 GB per run for dbCAN alone, on every genome.
Sizes are read from the directory entry and are effectively free. A database
update that leaves every file byte-count identical would evade this, which is
not a realistic way for a reference database to change.

Small text files ARE hashed in full — under the threshold below, content hashing
costs nothing and catches an edited mapping table, which is exactly the kind of
silent change that would alter results without altering sizes much.

Usage:
    fingerprint_database.py --name dbcan --path /db/archeaflow/dbcan
    fingerprint_database.py --name dbcan --path /db/... --name checkm2 --path /db/...
"""

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

# Files at or below this size are hashed in full. Mapping tables and small
# indices sit here; the multi-gigabyte DIAMOND and HMM databases do not.
CONTENT_HASH_MAX_BYTES = 8 * 1024 * 1024


def fingerprint_directory(path: Path) -> dict:
    """
    Build a reproducible fingerprint of one database directory.

    Returns the fingerprint hash, the file count, the total size, and the
    per-file manifest the hash was computed over — so a later reader can see
    exactly what was and was not covered, rather than trusting an opaque digest.
    """
    if not path.is_dir():
        raise ValueError(f"Not a directory: {path}")

    entries = []
    total_bytes = 0

    for item in sorted(path.rglob("*")):
        if not item.is_file():
            continue
        if item.name.startswith("."):
            continue  # .DS_Store and friends are not part of the database

        relative = item.relative_to(path).as_posix()
        size = item.stat().st_size
        total_bytes += size

        entry = {"file": relative, "bytes": size}

        if size <= CONTENT_HASH_MAX_BYTES:
            digest = hashlib.sha256()
            with open(item, "rb") as handle:
                for chunk in iter(lambda: handle.read(1 << 20), b""):
                    digest.update(chunk)
            entry["sha256"] = digest.hexdigest()

        entries.append(entry)

    if not entries:
        raise ValueError(
            f"{path} contains no files. An empty database directory produces a "
            f"fingerprint that would compare equal to any other empty one, so "
            f"this is refused rather than recorded."
        )

    # The hash covers name and size for every file, plus the content hash where
    # one was computed. Sorted, so it does not depend on filesystem order.
    manifest = "\n".join(
        f"{e['file']}\t{e['bytes']}\t{e.get('sha256', '-')}" for e in entries
    )

    return {
        "path": str(path),
        "fingerprint": hashlib.sha256(manifest.encode()).hexdigest(),
        "file_count": len(entries),
        "total_bytes": total_bytes,
        "content_hashed_below_bytes": CONTENT_HASH_MAX_BYTES,
        "files": entries,
    }


def main():
    parser = argparse.ArgumentParser(
        description="Fingerprint reference database directories for provenance."
    )
    parser.add_argument("--name", action="append", required=True,
                        help="Database name; repeat alongside --path.")
    parser.add_argument("--path", action="append", required=True,
                        help="Database directory; repeat alongside --name.")
    parser.add_argument("--output", "-o", default=None,
                        help="Write JSON here instead of stdout.")
    parser.add_argument("--summary", action="store_true",
                        help="Omit the per-file manifest, keeping only the hash "
                             "and totals. Use when the record goes in a table "
                             "rather than a provenance file.")
    args = parser.parse_args()

    if len(args.name) != len(args.path):
        raise SystemExit("--name and --path must be given the same number of times.")

    databases = {}
    for name, path in zip(args.name, args.path):
        try:
            record = fingerprint_directory(Path(path).expanduser())
        except ValueError as exc:
            raise SystemExit(f"ERROR: {name}: {exc}")

        if args.summary:
            record.pop("files")
        databases[name] = record
        print(f"# {name}: {record['fingerprint'][:16]} "
              f"({record['file_count']} files, "
              f"{record['total_bytes'] / 1e9:.2f} GB)", file=sys.stderr)

    document = {
        "recorded_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "note": (
            "Fingerprints identify WHICH database a run used, not which upstream "
            "release it was. Two runs sharing a fingerprint used identical "
            "database contents; a differing fingerprint means the database "
            "changed, but does not say how."
        ),
        "databases": databases,
    }

    text = json.dumps(document, indent=2)
    if args.output:
        Path(args.output).write_text(text + "\n")
    else:
        print(text)


if __name__ == "__main__":
    main()