#!/usr/bin/env python3
"""
validate_databases.py — ArcheaFlow reference-database validation.

Answers one question per database, honestly: **how far has this database
actually been verified?** Using the project's seven states:

    DECLARED            a path is configured
    ACQUIRED            the path exists and is not empty
    STRUCTURALLY_VALID  the components the tool needs are present and non-empty
    TOOL_ACCESSIBLE     the consuming tool can be found and reports a version
    EXECUTED            the tool has run against this database
    OUTPUT_VALIDATED    that run produced output ArcheaFlow could parse
    PRODUCTION_READY    all of the above, recorded with versions

WHAT THIS SCRIPT CAN AND CANNOT DETERMINE
-----------------------------------------
It determines the first four states. It CANNOT determine the last three:
those require the pipeline to run, and a script that inspected a directory
and declared PRODUCTION_READY would be exactly the "a directory exists so
the database works" error this project has repeatedly refused to make.

So EXECUTED and beyond are reported as NOT_EXECUTED with the command that
would establish them. That is the point of the tool: it tells you where the
evidence stops.

MARKER PROVENANCE
-----------------
Each database's required components carry a `confidence` field, because
they were not all established the same way:

  "source"  — read from the tool's own source or constants (dbCAN)
  "docs"    — the tool's documented database layout
  "layout"  — inferred from this repository's own fixture layout and the
              parameter the module passes; plausible but NOT verified
              against the tool

A "layout" marker being absent is reported as a WARNING, never a hard
failure: refusing to run because of an unverified expectation would be
worse than the gap it guards.

Usage:
    validate_databases.py --config db_paths.yml -o db_validation
    validate_databases.py --dbcan-db /db/dbcan --kraken2-db /db/kraken2 ...
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
from typing import Any, Dict, List, Optional

__version__ = "1.0.0"

# --- states -----------------------------------------------------------------

DECLARED = "DECLARED"
ACQUIRED = "ACQUIRED"
STRUCTURALLY_VALID = "STRUCTURALLY_VALID"
TOOL_ACCESSIBLE = "TOOL_ACCESSIBLE"
EXECUTED = "EXECUTED"
OUTPUT_VALIDATED = "OUTPUT_VALIDATED"
PRODUCTION_READY = "PRODUCTION_READY"
NOT_CONFIGURED = "NOT_CONFIGURED"

STATE_ORDER = [
    NOT_CONFIGURED, DECLARED, ACQUIRED, STRUCTURALLY_VALID,
    TOOL_ACCESSIBLE, EXECUTED, OUTPUT_VALIDATED, PRODUCTION_READY,
]

# --- registry ---------------------------------------------------------------
#
# One entry per production database. `required` components are what the tool
# cannot run without; `optional` are needed only for specific stages.

REGISTRY: List[Dict[str, Any]] = [
    {
        "name": "dbCAN",
        "param": "dbcan_db",
        "version": "5.1.2",
        "tool": "run_dbcan",
        "version_cmd": ["run_dbcan", "version"],
        "consumed_as": "--db_dir",
        "confidence": "source",
        # Required set widened after OBSERVING a real dbCAN 5.1.2 run:
        #   - the first three are step-1 searches. Missing them does NOT
        #     crash dbCAN; it writes an EMPTY overview.tsv and continues,
        #     which is the silent-wrong-result case this validator exists
        #     to prevent.
        #   - the last four are step-2 (CGC preprocessing) inputs. Missing
        #     them DOES crash dbCAN -- observed as
        #     FileNotFoundError: Database file not found: .../TCDB.dmnd
        "required": [
            "dbCAN.hmm", "dbCAN-sub.hmm", "CAZy.dmnd",
            "TCDB.dmnd", "STP.hmm", "sulfatlas_db.dmnd", "peptidase_db.dmnd",
        ],
        "optional": [
            "PUL.dmnd", "dbCAN-PUL.xlsx", "fam-substrate-mapping.tsv", "TF.hmm",
        ],
        "optional_note": (
            "PUL/mapping files are needed for easy_substrate step 4 "
            "(substrate prediction) only; TF handling is conditional on "
            "prokaryotic/fungal mode and was not confirmed for archaeal runs"
        ),
        "acquire": "run_dbcan database --db_dir <dir>",
        "approx_size": "~5 GB",
    },
    {
        "name": "eggNOG-mapper",
        "param": "eggnog_db",
        "version": "2.1.12",
        "tool": "emapper.py",
        "version_cmd": ["emapper.py", "--version"],
        "consumed_as": "--data_dir",
        "confidence": "docs",
        "required": ["eggnog.db", "eggnog_proteins.dmnd"],
        "optional": [],
        "acquire": "download_eggnog_data.py --data_dir <dir>",
        "approx_size": "~4 GB",
    },
    {
        "name": "InterProScan",
        "param": "interproscan_db",
        "version": "5.78-109.0",
        "tool": "interproscan.sh",
        "version_cmd": ["interproscan.sh", "--version"],
        "consumed_as": "bind-mount over the container data dir",
        "confidence": "layout",
        "required": [],
        "optional": ["interpro.xml", "pfam", "panther"],
        "optional_note": (
            "member-database layout varies by release; not verified against "
            "a prepared 5.78-109.0 data directory"
        ),
        "acquire": (
            "download and unpack the interproscan-<version>-data archive "
            "MATCHING the pinned binary release"
        ),
        "approx_size": "100+ GB",
        "note": (
            "InterProScan 5.x has no CLI flag for its data directory; "
            "ArcheaFlow bind-mounts it, so a container engine is REQUIRED"
        ),
    },
    {
        "name": "GTDB-Tk",
        "param": "gtdbtk_db",
        "version": "2.7.2",
        "tool": "gtdbtk",
        "version_cmd": ["gtdbtk", "--version"],
        "consumed_as": "GTDBTK_DATA_PATH",
        "confidence": "docs",
        "required": ["taxonomy", "markers", "msa"],
        "optional": ["metadata", "pplacer", "fastani"],
        "acquire": "download the GTDB-Tk reference package matching the tool release",
        "approx_size": "~98 GB",
    },
    {
        "name": "CheckM2",
        "param": "checkm2_db",
        "version": "1.1.0",
        "tool": "checkm2",
        "version_cmd": ["checkm2", "--version"],
        "consumed_as": "--database_path",
        "confidence": "docs",
        "required": ["uniref100.KO.1.dmnd"],
        "optional": [],
        "optional_note": (
            "CheckM2 1.1.0 is configured with the verified DIAMOND database "
            "file directly. The official CheckM2 testrun completed successfully "
            "against this file."
        ),
        "acquire": "checkm2 database --download --path <dir>",
        "approx_size": "~3 GB",
    },
    {
        "name": "BUSCO lineage",
        "param": "busco_lineage",
        "version": "6.1.0",
        "tool": "busco",
        "version_cmd": ["busco", "--version"],
        "consumed_as": "-l",
        "confidence": "docs",
        "required": ["dataset.cfg", "hmms"],
        "optional": ["refseq_db.faa.gz", "links_to_ODB.txt"],
        "acquire": "busco --download archaea_odb10  (then point at the lineage dir)",
        "approx_size": "small",
    },
    {
        "name": "Kraken2",
        "param": "kraken2_db",
        "version": "2.1.3",
        "tool": "kraken2",
        "version_cmd": ["kraken2", "--version"],
        "consumed_as": "--db",
        "confidence": "docs",
        # Stable across Kraken2 releases; this is the one hard structural check.
        "required": ["hash.k2d", "opts.k2d", "taxo.k2d"],
        "optional": ["seqid2taxid.map"],
        "acquire": "kraken2-build --standard --db <dir>",
        "approx_size": "50-100 GB",
    },
]

#: A prepared database this small is almost certainly a placeholder tree.
#: Reported, not failed: a legitimately tiny database is possible.
PLACEHOLDER_BYTES = 1_000_000


def dir_size(path: str, cap: int = 200_000) -> int:
    """Total bytes under *path*, stopping early once past the cap."""
    total = 0
    for root, _dirs, files in os.walk(path):
        for name in files:
            try:
                total += os.path.getsize(os.path.join(root, name))
            except OSError:
                pass
        if total > cap * 100:
            return total
    return total


def check_component(db_path: str, component: str) -> Dict[str, Any]:
    """Is one required/optional component present and non-empty?"""
    full = os.path.join(db_path, component)
    if os.path.isdir(full):
        entries = os.listdir(full)
        return {
            "component": component, "kind": "dir",
            "present": True, "empty": not entries,
        }
    if os.path.isfile(full):
        size = os.path.getsize(full)
        return {
            "component": component, "kind": "file",
            "present": True, "empty": size == 0, "bytes": size,
        }
    # Some components are versioned (CAZyDB-*.dmnd); match by prefix too.
    stem = component.split(".")[0]
    for entry in os.listdir(db_path) if os.path.isdir(db_path) else []:
        if entry.startswith(stem):
            full = os.path.join(db_path, entry)
            size = os.path.getsize(full) if os.path.isfile(full) else -1
            return {
                "component": component, "kind": "file", "present": True,
                "matched_as": entry, "empty": size == 0,
            }
    return {"component": component, "kind": None, "present": False, "empty": True}


def tool_version(entry: Dict[str, Any]) -> Dict[str, Any]:
    """Locate the consuming tool and ask it for its version.

    Records the EXECUTABLE PATH as well as the version, because a tool found
    on a stale PATH is a different tool from the one in the pipeline's conda
    environment -- a distinction that has already caused one wrong diagnosis
    on this project.
    """
    binary = entry["tool"]
    path = shutil.which(binary)
    if path is None:
        return {"found": False, "path": None, "observed_version": None}
    try:
        proc = subprocess.run(entry["version_cmd"], capture_output=True,
                              text=True, timeout=60)
        observed = (proc.stdout + proc.stderr).strip().splitlines()
        observed = observed[0] if observed else None
    except Exception as exc:  # noqa: BLE001
        return {"found": True, "path": path, "observed_version": None,
                "error": f"{type(exc).__name__}: {exc}"}
    return {"found": True, "path": path, "observed_version": observed}


def validate_one(entry: Dict[str, Any], db_path: Optional[str],
                 check_tools: bool) -> Dict[str, Any]:
    result: Dict[str, Any] = {
        "name": entry["name"],
        "param": entry["param"],
        "configured_version": entry["version"],
        "consumed_as": entry["consumed_as"],
        "marker_confidence": entry["confidence"],
        "path": db_path,
        "state": NOT_CONFIGURED,
        "warnings": [],
        "errors": [],
        "components": [],
        "notes": [],
        "acquire": entry["acquire"],
        "approx_size": entry.get("approx_size"),
    }
    if entry.get("note"):
        result["warnings"].append(entry["note"])

    if not db_path:
        # NOT an error. Configuring only some databases is legitimate -- a run
        # with --skip_annotation needs no dbCAN, eggNOG or InterProScan. The
        # exit code must mean "a database you configured is broken", not "you
        # did not pass all seven".
        result["notes"] = [
            f"--{entry['param'].replace('_', '-')} not configured; nothing to "
            f"validate. Required unless the corresponding stage is skipped."
        ]
        return result

    result["state"] = DECLARED

    if not os.path.exists(db_path):
        result["errors"].append(f"path does not exist: {db_path}")
        return result
    if not os.path.isdir(db_path):
        result["errors"].append(
            f"path is a file, not a directory: {db_path}. Every ArcheaFlow "
            f"database parameter expects a directory.")
        return result
    if not os.listdir(db_path):
        result["errors"].append(
            f"directory is empty: {db_path}. This is the most common "
            f"preparation failure -- a mount that did not attach, or an "
            f"archive that extracted into a nested subdirectory.")
        return result

    result["state"] = ACQUIRED

    size = dir_size(db_path)
    result["size_bytes"] = size
    if size < PLACEHOLDER_BYTES:
        result["warnings"].append(
            f"total size is {size} bytes -- this looks like a placeholder "
            f"fixture tree, not a prepared database. Reported rather than "
            f"failed, since a legitimately tiny database is possible.")

    # A production-sized database inside the test fixture tree is a real
    # problem: those paths are meant to hold stub placeholders, and a
    # multi-GB tree there will be picked up by `git add`.
    if "dummy_db" in os.path.abspath(db_path) and size > PLACEHOLDER_BYTES:
        result["warnings"].append(
            f"a production-sized database ({size} bytes) is inside the test "
            f"fixture tree ({db_path}). Production databases are supposed to "
            f"stay external to the repository; keep dummy_db/ as placeholders "
            f"and point this parameter at an external path.")

    missing_required, missing_optional, empty = [], [], []
    for component in entry["required"]:
        info = check_component(db_path, component)
        info["required"] = True
        result["components"].append(info)
        if not info["present"]:
            missing_required.append(component)
        elif info["empty"]:
            empty.append(component)
    for component in entry["optional"]:
        info = check_component(db_path, component)
        info["required"] = False
        result["components"].append(info)
        if not info["present"]:
            missing_optional.append(component)

    if missing_required:
        result["errors"].append(
            f"missing required component(s): {missing_required}. "
            f"Prepare with: {entry['acquire']}")
        return result
    if empty:
        result["errors"].append(f"present but EMPTY (0 bytes): {empty}")
        return result
    if missing_optional:
        note = entry.get("optional_note", "")
        result["warnings"].append(
            f"optional component(s) absent: {missing_optional}"
            + (f" -- {note}" if note else ""))

    if not entry["required"]:
        result["warnings"].append(
            "no required components are defined for this database, so "
            "STRUCTURALLY_VALID here means only 'non-empty directory'. The "
            "expected layout was not verified against the tool.")

    result["state"] = STRUCTURALLY_VALID

    if check_tools:
        tool = tool_version(entry)
        result["tool"] = tool
        if tool["found"] and tool.get("observed_version"):
            result["state"] = TOOL_ACCESSIBLE
            result["warnings"].append(
                f"observed tool version: {tool['observed_version']!r} at "
                f"{tool['path']} -- compare against the configured "
                f"{entry['version']}; ArcheaFlow does not assume they match.")
        elif tool["found"]:
            result["warnings"].append(
                f"{entry['tool']} found at {tool['path']} but did not report a "
                f"version")
        else:
            result["warnings"].append(
                f"{entry['tool']} not on PATH -- cannot advance past "
                f"STRUCTURALLY_VALID. Note this checks THIS shell's PATH, not "
                f"the conda environment Nextflow builds per process.")

    return result


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for entry in REGISTRY:
        ap.add_argument(f"--{entry['param'].replace('_', '-')}", default=None,
                        help=f"{entry['name']} database directory")
    ap.add_argument("--check-tools", action="store_true",
                    help="also look for each consuming tool on PATH and ask it "
                         "for its version (advances to TOOL_ACCESSIBLE)")
    ap.add_argument("-o", "--out-prefix", default="db_validation")
    args = ap.parse_args()

    results = [
        validate_one(entry, getattr(args, entry["param"]), args.check_tools)
        for entry in REGISTRY
    ]

    with open(f"{args.out_prefix}.json", "w", encoding="utf-8") as fh:
        json.dump({"validator_version": __version__, "databases": results},
                  fh, indent=2, sort_keys=True)
        fh.write("\n")

    with open(f"{args.out_prefix}.tsv", "w", encoding="utf-8") as fh:
        fh.write("database\tparam\tstate\tpath\tconfigured_version\t"
                 "marker_confidence\tn_errors\tn_warnings\n")
        for r in results:
            fh.write(f"{r['name']}\t{r['param']}\t{r['state']}\t"
                     f"{r['path'] or ''}\t{r['configured_version']}\t"
                     f"{r['marker_confidence']}\t{len(r['errors'])}\t"
                     f"{len(r['warnings'])}\n")

    width = max(len(r["name"]) for r in results)
    print(f"\n{'DATABASE'.ljust(width)}  STATE")
    print("-" * (width + 24))
    for r in results:
        print(f"{r['name'].ljust(width)}  {r['state']}")
        for e in r["errors"]:
            print(f"{' ' * width}    ERROR: {e}")
        for w in r["warnings"]:
            print(f"{' ' * width}    warn:  {w}")

    ready = [r for r in results if r["state"] == STRUCTURALLY_VALID
             or STATE_ORDER.index(r["state"]) >= STATE_ORDER.index(STRUCTURALLY_VALID)]
    print(f"\n{len(ready)}/{len(results)} databases reached "
          f"STRUCTURALLY_VALID or better.")
    print("NOT_EXECUTED for every database: EXECUTED, OUTPUT_VALIDATED and")
    print("PRODUCTION_READY require the pipeline to actually run. Establish")
    print("them with:  nextflow run . -profile <conda|docker> --input <sheet>")
    print("and confirm each tool consumed its database in the task logs.")

    # Exit non-zero only when a CONFIGURED database is broken.
    failed = [r for r in results if r["errors"]]
    unconfigured = [r for r in results if r["state"] == NOT_CONFIGURED]
    if unconfigured:
        print(f"\n{len(unconfigured)} database(s) not configured: "
              f"{', '.join(r['name'] for r in unconfigured)}. Not counted as "
              f"failures -- configure them, or skip the stages that need them.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
