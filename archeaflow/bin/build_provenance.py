#!/usr/bin/env python3
"""
build_provenance.py — assemble the provenance record for one pipeline run.

Answers, from the canonical directory alone and without the work directory:

    which pipeline version produced these tables?
    which Nextflow, which container engine, which command line?
    which reference databases, by content?
    which run was this, so two result sets can be told apart?

Why this is built at LAUNCH, not from software_versions.yml
-----------------------------------------------------------
`SOFTWARE_VERSIONS` aggregates `versions.yml` from every process that ran —
including `CANONICAL_TABLES`. Feeding its output back into `CANONICAL_TABLES`
would be a dependency cycle, and the DAG would deadlock.

Everything here is known before any process starts: Nextflow supplies the
session ID, manifest version and command line at workflow initialisation, and
the database fingerprints are read from stamps written when the databases were
staged. So the record is assembled once, up front, and passed in as a file.

Tool versions are NOT duplicated here. They land in
`pipeline_info/software_versions.yml`, keyed by the same `session_id` that
appears as `run_id` below — one join, no second copy that could disagree with
the first.

run_id
------
`run_id_short` is the first 8 characters of Nextflow's session UUID, and it is
what each canonical table carries as a column. The tables are large — an
18,009-row protein table repeating a 36-character UUID costs ~650 KB of
identical text — and 8 characters is unambiguous at any realistic number of
runs. The full UUID is recorded here, one lookup away.

Database fingerprints
---------------------
Read from `<database>/.archeaflow_fingerprint.json`, written by
`bin/fingerprint_database.py` when the database is staged. If the stamp is
absent the database is recorded as UNFINGERPRINTED rather than omitted: a
reader must be able to see that a database went unrecorded, because silence
would read as "no database was used".

Usage:
    build_provenance.py --run-id <uuid> --pipeline-version 0.1.0-dev \\
        --nextflow-version 26.04.6 --container-engine docker \\
        --command-line "nextflow run ." --input samplesheet.csv \\
        --database dbcan=/db/archeaflow/dbcan \\
        --output provenance.yml
"""

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

FINGERPRINT_STAMP = ".archeaflow_fingerprint.json"


def read_database_record(name: str, path_text: str) -> dict:
    """
    Describe one reference database, from its staging fingerprint where present.

    An unstamped or missing database is recorded explicitly rather than skipped.
    An omitted entry reads as "this run used no such database", which is a
    different and stronger claim than "we did not record which one".
    """
    path = Path(path_text).expanduser()

    if not path.is_dir():
        return {
            "path": str(path),
            "status": "ABSENT",
            "note": "Directory does not exist at the recorded path.",
        }

    stamp = path / FINGERPRINT_STAMP
    if not stamp.is_file():
        return {
            "path": str(path),
            "status": "UNFINGERPRINTED",
            "note": (
                f"No {FINGERPRINT_STAMP} in this directory. Which database "
                f"content produced these results is therefore unrecorded. "
                f"Stamp it with: bin/fingerprint_database.py --name {name} "
                f"--path {path} -o {stamp}"
            ),
        }

    try:
        document = json.loads(stamp.read_text())
    except (json.JSONDecodeError, OSError) as exc:
        return {
            "path": str(path),
            "status": "UNREADABLE",
            "note": f"{FINGERPRINT_STAMP} could not be read: {exc}",
        }

    # The stamp may hold several databases; take the matching one, else the
    # only one present.
    databases = document.get("databases", {})
    record = databases.get(name)
    if record is None and len(databases) == 1:
        record = next(iter(databases.values()))
    if record is None:
        return {
            "path": str(path),
            "status": "UNMATCHED",
            "note": f"{FINGERPRINT_STAMP} contains no entry named {name!r}.",
        }

    return {
        "path": str(path),
        "status": "FINGERPRINTED",
        "fingerprint": record.get("fingerprint"),
        "file_count": record.get("file_count"),
        "total_bytes": record.get("total_bytes"),
        "stamped_at": document.get("recorded_at"),
    }


def as_yaml(value, indent: int = 0) -> str:
    """
    Render a nested dict/list/scalar as YAML.

    Written out rather than importing PyYAML: this script runs in
    CANONICAL_TABLES, which has no container, so its dependencies are whatever
    the host provides. The structure here is shallow and fully known, so a
    dependency is not worth the fragility.
    """
    pad = "  " * indent
    lines = []

    if isinstance(value, dict):
        for key, item in value.items():
            if isinstance(item, (dict, list)) and item:
                lines.append(f"{pad}{key}:")
                lines.append(as_yaml(item, indent + 1))
            elif isinstance(item, (dict, list)):
                lines.append(f"{pad}{key}: {{}}" if isinstance(item, dict) else f"{pad}{key}: []")
            else:
                lines.append(f"{pad}{key}: {scalar(item)}")
    elif isinstance(value, list):
        for item in value:
            lines.append(f"{pad}- {scalar(item)}")
    else:
        lines.append(f"{pad}{scalar(value)}")

    return "\n".join(lines)


def scalar(value) -> str:
    """Quote a scalar only where YAML would otherwise misread it."""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)

    text = str(value)
    needs_quotes = (
        text == ""
        or text[0] in "&*!|>%@`{[" 
        or ": " in text
        or text.endswith(":")
        or "#" in text
        or text.strip() != text
    )
    return f'"{text}"' if needs_quotes else text


def main():
    parser = argparse.ArgumentParser(
        description="Assemble the provenance record for one pipeline run."
    )
    parser.add_argument("--run-id", required=True, help="Nextflow session UUID.")
    parser.add_argument("--pipeline-version", required=True)
    parser.add_argument("--nextflow-version", required=True)
    parser.add_argument("--container-engine", default="none")
    parser.add_argument("--command-line", default="")
    parser.add_argument("--input", default="", help="Samplesheet path.")
    parser.add_argument("--started-at", default="")
    parser.add_argument("--database", action="append", default=[],
                        metavar="NAME=PATH",
                        help="Reference database, repeatable. e.g. dbcan=/db/dbcan")
    parser.add_argument("--output", "-o", required=True)
    args = parser.parse_args()

    databases = {}
    for spec in args.database:
        if "=" not in spec:
            raise SystemExit(f"--database expects NAME=PATH, got {spec!r}")
        name, _, path_text = spec.partition("=")
        if not path_text:
            continue  # an unset param arrives as an empty path; skip silently
        databases[name] = read_database_record(name, path_text)

    document = {
        "run": {
            "run_id": args.run_id,
            "run_id_short": args.run_id[:8],
            "started_at": args.started_at or datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "pipeline_version": args.pipeline_version,
            "nextflow_version": args.nextflow_version,
            "container_engine": args.container_engine,
            "input_samplesheet": args.input,
            "command_line": args.command_line,
        },
        "databases": databases,
        "notes": {
            "tool_versions": (
                "In pipeline_info/software_versions.yml, keyed by the same "
                "session id as run_id. Not duplicated here — a second copy "
                "could disagree with the first."
            ),
            "run_id_short": (
                "The first 8 characters of run_id. Each canonical table carries "
                "it as a column, so a table separated from this file can still "
                "be traced back to its run."
            ),
            "database_fingerprints": (
                "Identify WHICH database content a run used, not which upstream "
                "release. Equal fingerprints mean identical content; differing "
                "ones mean the database changed, but not how."
            ),
        },
    }

    text = "# ArcheaFlow run provenance\n" + as_yaml(document) + "\n"
    Path(args.output).write_text(text)

    unrecorded = [n for n, d in databases.items() if d["status"] != "FINGERPRINTED"]
    if unrecorded:
        print(f"# WARNING: database(s) without a fingerprint: {', '.join(unrecorded)}. "
              f"Which database content produced these results is unrecorded.",
              file=sys.stderr)

    print(f"# provenance: run {args.run_id[:8]}, {len(databases)} database(s)",
          file=sys.stderr)


if __name__ == "__main__":
    main()
