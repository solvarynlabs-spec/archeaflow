#!/usr/bin/env python3
"""
collate_versions.py — merge per-process versions.yml into one provenance record.

Each input file was written by a real Nextflow task, normally by asking the
tool itself for its version at run time. This script only merges them; it
never supplies a version from documentation, from a container tag, or from
a conda pin. A process that did not run contributes no file, so it gets no
entry — the record therefore cannot claim a tool executed when it did not.

`-stub-run` is recorded explicitly: stub blocks emit version strings without
running the tool, so an unqualified record of them would assert an execution
that never happened.
"""

import argparse
import os
import sys

# Local, dependency-free YAML helpers. `import yaml` used to be here and made
# this the one process that could not complete a `-stub` run: the host's bare
# python3 (macOS system python) has no PyYAML, and a stub run has no conda
# environment or container to supply it. See bin/versions_yaml.py.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from versions_yaml import dump_yaml, parse_versions_yaml

__version__ = "1.0.0"


def load_versions(paths):
    """Merge {process: {tool: version}} maps, reporting genuine conflicts."""
    merged = {}
    conflicts = []
    for path in paths:
        try:
            with open(path) as fh:
                doc = parse_versions_yaml(fh.read(), path)
        except Exception as exc:
            # A malformed versions.yml is a real provenance defect. Say so
            # loudly rather than dropping it and shipping a record that
            # silently omits a tool that ran.
            raise SystemExit(f"[collate_versions] cannot parse {path}: {exc}")
        if not doc:
            continue
        if not isinstance(doc, dict):
            raise SystemExit(
                f"[collate_versions] {path}: expected a mapping of "
                f"process -> {{tool: version}}, got {type(doc).__name__}"
            )
        for process, tools in doc.items():
            if not isinstance(tools, dict):
                raise SystemExit(
                    f"[collate_versions] {path}: process {process!r} should map "
                    f"to {{tool: version}}, got {type(tools).__name__}"
                )
            existing = merged.setdefault(process, {})
            for tool, version in tools.items():
                version = str(version).strip()
                if tool in existing and existing[tool] != version:
                    conflicts.append(f"{process}.{tool}: {existing[tool]!r} vs {version!r}")
                existing[tool] = version
    return merged, conflicts


_BAD_VERSION_MARKERS = (
    "command not found", "no such file", "not recognized",
    "traceback", "error:", "permission denied",
)


def sanitize_version(process, tool, version):
    """Return (clean_version_or_None, problem_or_None).

    A captured "version" that is an error message or empty is NOT a version.
    Observed in a real stub run before the module stubs were fixed:

        fastani: "/Users/.../.command.sh: line 4: fastANI: command not found"
        gtdbtk:  line
        mash:    ""

    Recording these fabricates provenance and embeds absolute filesystem
    paths in a record that is supposed to contain none. Rejected rather than
    repaired: the real version cannot be recovered from an error message, and
    a plausible substitute would be indistinguishable from a genuine capture.
    """
    text = str(version).strip()
    if not text:
        return None, f"{process}.{tool}: version capture produced an empty string"
    lowered = text.lower()
    for marker in _BAD_VERSION_MARKERS:
        if marker in lowered:
            return None, (f"{process}.{tool}: version capture produced an error "
                          f"message, not a version")
    if "/" in text or "\\" in text:
        return None, (f"{process}.{tool}: version capture contains a filesystem "
                      f"path; provenance records must not embed paths")
    if len(text) > 100 or "\n" in text:
        return None, f"{process}.{tool}: version capture is not a version string"
    return text, None


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--inputs", nargs="+", required=True,
                    help="per-process versions.yml files (from executed tasks)")
    ap.add_argument("--pipeline-name", required=True)
    ap.add_argument("--pipeline-version", required=True)
    ap.add_argument("--nextflow-version", required=True)
    ap.add_argument("--container-engine", default="none")
    ap.add_argument("--run-id", default="unknown")
    ap.add_argument("--stub-run", default="false")
    ap.add_argument("--out", required=True)
    ap.add_argument("--out-mqc", required=True)
    args = ap.parse_args()

    stub = str(args.stub_run).lower() in ("true", "1", "yes")

    versions, conflicts = load_versions(args.inputs)
    for c in conflicts:
        print(f"[collate_versions] WARNING: conflicting versions for {c} — "
              f"keeping the last seen. Two tasks of the same process reported "
              f"different tool versions, which means the environment was not "
              f"consistent across the run.", file=sys.stderr)

    # Plain dicts: PyYAML's SafeDumper cannot represent OrderedDict, and
    # dicts have preserved insertion order since Python 3.7 anyway.
    record = {}
    record["run"] = dict([
        ("pipeline", args.pipeline_name),
        ("pipeline_version", args.pipeline_version),
        ("nextflow_version", args.nextflow_version),
        ("container_engine", args.container_engine),
        ("session_id", args.run_id),
        # The distinction that keeps this artifact honest.
        ("execution", "stub" if stub else "real"),
    ])
    if stub:
        record["run"]["stub_run_warning"] = (
            "This was a -stub-run. Versions below were emitted by stub blocks "
            "WITHOUT executing the tools. They record what would have run, not "
            "what did. Do not cite this file as evidence of tool execution."
        )
    # Reject unusable captures rather than writing them as versions.
    problems = []
    cleaned = {}
    for proc, tools in sorted(versions.items()):
        kept = {}
        for tool, raw in sorted(tools.items()):
            value, problem = sanitize_version(proc, tool, raw)
            if problem:
                problems.append(problem)
                kept[tool] = None
            else:
                kept[tool] = value
        cleaned[proc] = kept
    record["processes"] = cleaned

    if problems:
        record["version_capture_problems"] = problems
        for problem in problems:
            print(f"[collate_versions] WARNING: {problem}", file=sys.stderr)

    with open(args.out, "w") as fh:
        fh.write(dump_yaml(record))

    # MultiQC-consumable form.
    rows = "\n".join(
        f"        <dt>{proc}</dt><dd><samp>{', '.join(f'{t} {v}' for t, v in sorted(tools.items()))}</samp></dd>"
        for proc, tools in sorted(versions.items())
    )
    mqc = dict([
        ("id", "software_versions"),
        ("section_name", f"{args.pipeline_name} Software Versions"),
        ("section_href", "https://github.com/"),
        ("plot_type", "html"),
        ("description", "collected at run time from the processes that executed"
                        + (" (STUB RUN — tools not executed)" if stub else "")),
        ("data", f"<dl class='dl-horizontal'>\n{rows}\n        </dl>"),
    ])
    with open(args.out_mqc, "w") as fh:
        fh.write(dump_yaml(mqc))

    if problems and not stub:
        # In a REAL run a failed version capture is a provenance defect: the
        # record would claim a tool ran without saying which version. In a
        # stub run no tool executed anyway, so it is reported but not fatal.
        print(f"[collate_versions] {len(problems)} version capture(s) failed in a "
              f"REAL run. Refusing to publish a provenance record with unusable "
              f"versions.", file=sys.stderr)
        return 1

    n_tools = sum(len(t) for t in versions.values())
    print(f"[collate_versions] {len(versions)} processes, {n_tools} tool versions "
          f"({'STUB' if stub else 'real execution'})")
    return 0


if __name__ == "__main__":
    # sys.exit(main()) -- NOT bare main(). Calling main() without propagating
    # its return value discards the exit code entirely, so a real run with
    # unusable version captures returned 0 and Nextflow saw a success.
    sys.exit(main())
