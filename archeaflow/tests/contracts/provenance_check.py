"""
check_provenance — the validator addition for canonical/provenance.yml.

Paste the function below into tests/contracts/validate_canonical.py and call it
from main(), or apply the patch in the accompanying message.

WHY THIS CHECK EXISTS, SPECIFICALLY
-----------------------------------
The first working version of PROVENANCE wrote a well-formed provenance.yml that
recorded `status: ABSENT` for five databases that were all present. An escaped
`$` in the Groovy meant the literal string `${params.dbcan_db}` reached the
script as a path. Nextflow exited 0, the file published normally, and the record
confidently stated the opposite of the truth.

A provenance record that states the wrong thing is worse than no record: it is
believed. So this does not check that the file EXISTS — it checks that the file
SAYS something, and that what it says is consistent with the tables beside it.
"""

import re
from pathlib import Path


def parse_simple_yaml(text):
    """
    Read the flat two-level structure provenance.yml uses.

    Deliberately not PyYAML: validate_canonical.py has no third-party imports
    so it can run wherever the canonical data is, including a machine that only
    received the archived directory.
    """
    document = {}
    section = None
    subsection = None

    for raw in text.splitlines():
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue

        indent = len(raw) - len(raw.lstrip())
        line = raw.strip()

        if ":" not in line:
            continue
        key, _, value = line.partition(":")
        key, value = key.strip(), value.strip().strip('"')

        if indent == 0:
            section = key
            subsection = None
            document[section] = {} if not value else value
        elif indent == 2 and section:
            if value:
                if isinstance(document.get(section), dict):
                    document[section][key] = value
                subsection = None
            else:
                subsection = key
                document.setdefault(section, {})[key] = {}
        elif indent >= 4 and section and subsection:
            document[section][subsection][key] = value

    return document


def check_provenance(tables, report, canonical_dir):
    """
    The canonical directory must be able to say what produced it.

    Checks, in order of what would actually mislead a reader:
      1. the file exists at all
      2. it names a run
      3. at least one database is FINGERPRINTED — not merely listed
      4. no database is silently missing its path
      5. the run_id in the tables matches the run_id here (when B is applied)
    """
    path = Path(canonical_dir) / "provenance.yml"

    if not path.is_file():
        report.add("provenance record present", "FAIL",
                   "canonical/provenance.yml absent — this dataset cannot say "
                   "which pipeline version or database produced it")
        return

    document = parse_simple_yaml(path.read_text())
    run = document.get("run", {})
    databases = document.get("databases", {})

    run_id = run.get("run_id", "")
    report.ok("provenance names a run", bool(run_id) and run_id != "stub",
              f"run_id={run_id[:8] or 'MISSING'}"
              + (" (STUB — not a real run)" if run_id == "stub" else ""))

    report.ok("provenance names a pipeline version",
              bool(run.get("pipeline_version")),
              run.get("pipeline_version", "MISSING"))

    # The check that would have caught the escaped-$ defect: a record listing
    # databases it could not find is worse than one listing none, because it
    # reads as "no database was used" rather than "we failed to look".
    if not databases:
        report.add("databases fingerprinted", "FAIL",
                   "no databases recorded at all")
    else:
        statuses = {name: entry.get("status", "?") for name, entry in databases.items()}
        fingerprinted = [n for n, s in statuses.items() if s == "FINGERPRINTED"]
        report.ok("databases fingerprinted", bool(fingerprinted),
                  f"{len(fingerprinted)} of {len(databases)}: "
                  + ", ".join(f"{n}={s}" for n, s in sorted(statuses.items())))

        # A path that still contains ${...} means Groovy interpolation failed
        # and the record is describing a string, not a directory.
        uninterpolated = [n for n, e in databases.items()
                          if "${" in str(e.get("path", ""))]
        report.ok("database paths are resolved", not uninterpolated,
                  f"{uninterpolated} carry an uninterpolated ${{...}}"
                  if uninterpolated else "no unresolved paths")

    # Cross-check against the tables, once they carry run_id (part B).
    # mag_table is excluded on purpose (MAG05-C): its run_id column carries the
    # MAG05 sub-run id from the handoff, not this session's stamp.
    run_id_short = run.get("run_id_short", "")
    tables_with_run_id = [
        name for name, rows in tables.items()
        if name != "mag_table"
        and rows and "run_id" in rows[0]
    ]

    if not tables_with_run_id:
        report.skip("tables match the provenance run",
                    "no table carries a run_id column yet")
        return

    mismatched = []
    for name in tables_with_run_id:
        values = {r["run_id"] for r in tables[name]}
        if values != {run_id_short}:
            mismatched.append(f"{name}={sorted(values)[:2]}")

    report.ok("tables match the provenance run", not mismatched,
              f"{len(tables_with_run_id)} table(s) checked against "
              f"run_id_short={run_id_short}"
              + (f"; mismatched: {mismatched}" if mismatched else ""))
