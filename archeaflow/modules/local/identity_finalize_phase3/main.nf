//
// IDENTITY_FINALIZE_PHASE3 — parent-side, additive assembly/binning identity.
//
// The MAG adapter publishes namespaced execution evidence under
// `metadata.phase3`. This process never rewrites that envelope: it builds an
// in-memory flat view for the parent helper, locates the exact normalized
// assembly FASTA staged by ADAPTER_RESULT_CONSUMER, and invokes the same
// `finalize-phase3` command the unit tests exercise. All TSV writes and
// attempt-index allocations remain inside the persistent identity root.
//
process IDENTITY_FINALIZE_PHASE3 {
    tag "phase3-finalize"

    label 'process_single'

    input:
    // Adapter result, envelope, and handoff basenames repeat across adapters.
    // They arrive as value paths: the process reads the exact staged artifacts
    // without forcing Nextflow to collapse them into one work directory.
    val results
    val envelopes
    path summary
    val handoffs
    val identity_python
    val identity_provenance
    val identity_root
    val additional_args_stages

    output:
    path "phase3_artifacts/*.tsv"      , emit: artifacts
    path "phase3_summaries/*.json"     , emit: summaries
    path "phase3_metadata/*.json"      , emit: metadata
    path "versions.yml"                , emit: versions

    script:
    def results_env = results.collect { it.toString() }.join('\t')
    def envelope_env = envelopes.collect { it.toString() }.join('\t')
    def handoff_env = handoffs.collect { it.toString() }.join('\t')
    def extra = additional_args_stages?.toString() ?: ''
    def extra_quoted = "'" + extra.replace("'", "'\\''") + "'"
    """
    mkdir -p phase3_artifacts phase3_summaries phase3_metadata

    PHASE3_PARENT_PYTHON="${identity_python}" \\
    PHASE3_HELPER="${projectDir}/bin/identity/identity_parent.py" \\
    PHASE3_HELPER_DIR="${projectDir}/bin/identity" \\
    PHASE3_IDENTITY_PROVENANCE="${identity_provenance}" \\
    PHASE3_ROOT="${identity_root}" \\
    PHASE3_RESULTS='${results_env}' \\
    PHASE3_ENVELOPES='${envelope_env}' \\
    PHASE3_SUMMARY="${summary}" \\
    PHASE3_HANDOFFS='${handoff_env}' \\
    PHASE3_ADDITIONAL_ARGS_STAGES=${extra_quoted} \\
    "${identity_python}" - <<'PY'
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import yaml

helper_dir = os.environ["PHASE3_HELPER_DIR"]


def fail(message):
    sys.stderr.write(f"IDENTITY_FINALIZE_PHASE3: {message}\\n")
    sys.exit(1)


def dump_json(document):
    # YAML timestamps are legitimate adapter evidence; stringify non-JSON
    # scalars rather than inventing semantic conversions.
    return json.dumps(document, indent=2, default=str) + "\\n"


def paths(name):
    return [Path(item) for item in os.environ.get(name, "").split("\\t") if item]


def load_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        fail(f"cannot parse JSON {path}: {exc}")


def load_yaml(path):
    try:
        document = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
        fail(f"cannot parse YAML {path}: {exc}")
    if not isinstance(document, dict):
        fail(f"{path} is not a YAML mapping")
    return document


def handoff_documents():
    found = []
    for candidate in paths("PHASE3_HANDOFFS"):
        if not candidate.is_dir():
            continue
        manifest = candidate / "run_manifest.yml"
        if not manifest.is_file():
            continue
        document = load_yaml(manifest)
        if document.get("pipeline") == "nf-core/mag":
            found.append((candidate, document))
    return found


def find_assembly_fasta(phase3, run_id, sample_id):
    # Resolve the assembly from the staged normalized MAG handoff only.
    for directory, manifest in handoff_documents():
        if str(manifest.get("run_id") or "") != str(run_id):
            continue
        samples = manifest.get("samples")
        if not isinstance(samples, list):
            continue
        declared = {
            str(item.get("sample_id") or "")
            for item in samples
            if isinstance(item, dict)
        }
        if sample_id not in declared:
            continue
        preferred = directory / "assembly" / sample_id / f"{sample_id}.contigs.fa"
        if preferred.is_file():
            return str(preferred.resolve())
        candidates = sorted(directory.rglob("*.contigs.fa"))
        if len(candidates) == 1:
            return str(candidates[0].resolve())
        if candidates:
            fail(
                f"assembly FASTA for sample {sample_id!r} is ambiguous in {directory}: "
                f"{[str(item) for item in candidates]!r}"
            )
    direct = phase3.get("assembly_fasta")
    if isinstance(direct, str) and direct and Path(direct).is_file():
        return str(Path(direct).resolve())
    fail(
        f"no staged assembly FASTA for MAG run {run_id!r} sample {sample_id!r}; "
        "missing evidence is never inferred"
    )


def safe_name(value):
    text = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(value)).strip("_")
    return text or "run"


parent_python = os.environ["PHASE3_PARENT_PYTHON"]
helper = os.environ["PHASE3_HELPER"]
root = os.environ["PHASE3_ROOT"]
summary = load_json(os.environ["PHASE3_SUMMARY"])
envelope_documents = [load_json(path) for path in paths("PHASE3_ENVELOPES")]
processed = []
skipped = []

for result_path in paths("PHASE3_RESULTS"):
    result = load_yaml(result_path)
    if result.get("adapter") != "mag":
        continue
    run_id = str(result.get("run_id") or "")
    phase3 = result.get("metadata", {}).get("phase3")
    if not isinstance(phase3, dict):
        skipped.append({"run_id": run_id, "reason": "missing namespaced phase3 evidence"})
        continue
    matches = [
        envelope
        for envelope in envelope_documents
        if envelope.get("adapter") == "mag" and envelope.get("run_id") == run_id
    ]
    if len(matches) != 1:
        fail(
            f"expected exactly one identity envelope for mag run {run_id!r}, "
            f"found {len(matches)}"
        )
    envelope = matches[0]
    samples = envelope.get("samples")
    if not isinstance(samples, list) or len(samples) != 1:
        skipped.append({"run_id": run_id, "reason": "Phase 3 v1 requires one sample"})
        continue
    sample_id = str(samples[0].get("sample_id") or "")
    phase3 = dict(phase3)
    if str(phase3.get("assembly_status", "SUCCESS")).upper() == "SUCCESS":
        phase3["assembly_fasta"] = find_assembly_fasta(phase3, run_id, sample_id)
    else:
        phase3.pop("assembly_fasta", None)

    # The adapter's native metadata is preserved verbatim; only this parent
    # command flattens the namespaced Phase 3 block in memory.
    metadata_document = {"phase3": phase3}
    for key, value in result.get("metadata", {}).items():
        if key != "phase3":
            metadata_document.setdefault(key, value)

    metadata_file = Path("phase3_metadata") / f"{safe_name(run_id)}.json"
    output_file = Path("phase3_summaries") / f"{safe_name(run_id)}.json"
    metadata_file.write_text(dump_json(metadata_document), encoding="utf-8")

    command = [
        parent_python,
        helper,
        "finalize-phase3",
        "--root", root,
        "--envelope", str(Path("phase3_metadata") / f"{safe_name(run_id)}.envelope.json"),
        "--summary-input", str(Path("phase3_metadata") / f"{safe_name(run_id)}.summary.json"),
        "--metadata", str(metadata_file),
        "--output-dir", "phase3_artifacts",
        "--output", str(output_file),
    ]
    Path(command[command.index("--envelope") + 1]).write_text(
        dump_json(envelope), encoding="utf-8"
    )
    Path(command[command.index("--summary-input") + 1]).write_text(
        dump_json(summary), encoding="utf-8"
    )
    extra = os.environ.get("PHASE3_ADDITIONAL_ARGS_STAGES", "")
    if extra:
        command.extend(["--additional-args-stages", extra])
    subprocess.run(command, check=True)
    processed.append({
        "run_id": run_id,
        "sample_id": sample_id,
        "summary": str(output_file),
    })

if not processed:
    # Header-only artifacts make the additive seam explicit for runs without a
    # MAG dispatch; no attempt index is allocated and no object is published.
    empty_writer = r'''
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import phase3_identity as p3
for schema in p3.SCHEMA_BY_FILENAME.values():
    (Path("phase3_artifacts") / schema.filename).write_text(
        "\\t".join(schema.header) + "\\n", encoding="utf-8"
    )
'''
    subprocess.run([parent_python, "-c", empty_writer, helper_dir], check=True)
    no_phase3 = dump_json({"processed": [], "skipped": skipped})
    (Path("phase3_summaries") / "no_phase3.json").write_text(no_phase3, encoding="utf-8")
    (Path("phase3_metadata") / "no_phase3.json").write_text(no_phase3, encoding="utf-8")

report = {
    "processed": processed,
    "skipped": skipped,
    "submission_id": summary.get("submission_id"),
}
Path("phase3_summaries", "phase3_run_summary.json").write_text(
    dump_json(report), encoding="utf-8"
)
PY

cat <<-END_VERSIONS > versions.yml
"${task.process}":
    archeaflow_identity: 1.1.0
    python: \$("${identity_python}" --version 2>&1 | sed 's/^Python //')
END_VERSIONS
    """
}
