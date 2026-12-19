//
// ADAPTER_RESULT_CONSUMER — the parent-side execution/result boundary
//
// Consumes the standardized adapter_result.yml envelope ADAPTER_INTEGRATION
// produces (one validated record per dispatched request) and answers exactly
// three questions:
//
//     1. Did the child execution succeed?   (execution_status)
//     2. What did the child claim to run?   (adapter/pipeline/version/run_id)
//     3. Where are its artifacts?           (outdir/work_dir + declared paths)
//
// It does NOT interpret biological contents: `outputs` is treated as an
// opaque mapping (FUNCScan AMP/ARG/BGC rows, MAG05 bins, dbCAN hits...).
// Adapter-native semantic parsing is the 2G-B normalization layer's job, run
// per-adapter with the adapter's semantics understood. This process never
// reads any value inside `outputs` beyond its mapping-ness.
//
// THE CONTRACT IT ENFORCES (parent-side re-validation of core/registry.py
// AdapterResult.as_dict)
//
//   Required, always:
//     adapter, pipeline, pipeline_version, run_id         non-empty strings
//     adapter_status      in {OK, ERROR}
//     execution_status    in {SUCCESS, FAILED}
//     exit_code           present, numeric or null
//     outdir, work_dir    non-empty strings (materialized roots)
//     outputs, metadata, lifecycle                        mappings
//     warnings, errors, command                           lists
//     lifecycle values    in {SUCCESS, FAILED, NOT_IMPLEMENTED, NOT_REACHED}
//   Required on SUCCESS envelopes:
//     exit_code == 0
//     outdir and work_dir exist on the executing node
//     every non-empty metadata path field that the envelope DECLARES as an
//     artifact (run_metadata_path, stdout_log, stderr_log, manifest_path,
//     plan_path) exists. These are envelope-level artifact references; the
//     per-adapter artifact layout inside `outputs` (e.g. MAG05 bin FASTA
//     paths, FUNCScan stage roots) is validated by 2G-B normalization, which
//     owns adapter-specific semantics.
//     when the envelope DECLARES outputs.normalized_root (the normalized
//     handoff a normalize_outputs stage produced), that handoff is validated
//     structurally and nothing more: the root must exist, carry its
//     run_manifest.yml, and every non-empty normalized_records file
//     reference must exist on disk. No biological value inside the records
//     is ever read or interpreted here.
//
// SUCCESS / FAILURE SEMANTICS (established policy)
//
// Dispatch (ADAPTER_DISPATCH) is the execution GATE: core.cli exits 1 when a
// handled request reports adapter_status ERROR, and 2 when the request is
// invalid — either way the dispatch task FAILS and no result is emitted, so
// a failed child stops the workflow before the parent could misread it. This
// is the hard-fail policy already established in Stage 2E.
//
// The consumer is the RECORD layer, reached only by results the gate passed.
// It re-validates the envelope contract and soft-passes explicit-failure
// envelopes (adapter_status ERROR and/or execution_status FAILED) as
// validated records marked `validated_status: FAILED` — never as success —
// so future consumers can gate on artifacts.yml.validated_status instead of
// assuming outputs exist. Malformed envelopes (unparseable YAML, missing
// required fields, invalid statuses, a SUCCESS envelope whose declared
// artifact roots/paths do not exist) are contract violations and fail the
// task loudly — the parent must never accept a result it cannot read.
//
// The consumer is passive: it never decides whether an adapter runs, never
// triggers execution, and never inspects `outputs`. Capability planning is
// a later milestone.
//
// CHANNEL SHAPE: ADAPTER_INTEGRATION.out.result is a channel of the
// adapter_result.yml files only — there is no side-car meta. Identity and
// provenance travel inside the envelope (run_id, metadata.sample_id,
// outputs.*.genome_id...) and are preserved untouched; this process never
// invents identity.
//
// 2G-C TRANSPORT: the `normalized` output makes a validated, SUCCESS handoff
// consumable as a canonical-registration input. For exactly those envelopes —
// adapter OK, execution SUCCESS, a declared normalized_root whose
// run_manifest.yml declares the nf-core/funcscan pipeline (2G-C), the
// nf-core/mag pipeline with a manifest_version "1.1" handoff (MAG05-C), or
// the nf-core/taxprofiler pipeline with a manifest_version "1.1" handoff
// (Stage 2I) — the whole handoff is copied into this task's workdir and emitted
// paired with a `normalized_identity.tsv` carrying the canonical manifest line
// (genome_id<TAB>staged_dir_name). Identity is synthesized from the handoff
// itself and cross-checked against the envelope's own sample claims; no
// biological cell inside the records is ever read here. Legacy handoff shapes
// (a MAG envelope whose manifest is not v1.1, or any pipeline neither
// nf-core/funcscan nor nf-core/mag nor nf-core/taxprofiler) are validated
// structurally as above and are NOT transported — the v1.1 requirement exists
// so the newly contractual fields are never silently lost by an earlier
// manifest version, and v1.0 tolerance is the adapter parser's job, not this
// transport's. Nothing is emitted for FAILED envelopes or for SUCCESS
// envelopes without a registerable handoff, so the canonical layer sees an
// empty channel rather than a fabricated record.
//
// PROVENANCE TRANSPORT: for every validated envelope, the consumer publishes
// the provenance artifact the envelope references (outputs.provenance.path or
// metadata.provenance_path) into the adapter result bundle at
// provenance/<basename>, atomically. Only a small YAML mapping is copied
// (<= 1 MiB); databases and large trees are never touched. The copied document
// keeps its own run_id and child pipeline/session identity; the adapter
// envelope's run_id is recorded separately in artifacts.yml. A missing,
// invalid, failed or absent provenance is recorded with a distinct status
// (MISSING, INVALID, REJECTED, FAILED, NOT_IMPLEMENTED, NOT_REACHED,
// NOT_APPLICABLE) and nothing is fabricated. MAG and FUNCScan currently report
// register_provenance NOT_IMPLEMENTED; their bundles remain provenance-free
// but carry that fact in artifacts.yml.
//

process ADAPTER_RESULT_CONSUMER {
    tag "${result_file}"
    label 'process_single'

    conda "${moduleDir}/environment.yml"

    input:
    path(result_file)

    output:
    path "adapter_result_validated.yml", emit: result_validated
    path "artifacts.yml"               , emit: artifacts
    tuple path("normalized_identity.tsv"), path("normalized_handoffs/*"), optional: true, emit: normalized
    path "dispatch_bundle/**"          , emit: bundle

    when:
    task.ext.when == null || task.ext.when

    script:
    def result_name = result_file.name
    """
    python3 - <<'PY'
import os, shutil, sys, yaml

sys.path.insert(0, "${projectDir}/bin")
from adapter_dispatch_paths import bundle_dir as dispatch_bundle_dir
from adapter_provenance import publish_provenance
from taxprofiler_handoff import HandoffError, filter_handoff_records

def fail(message):
    sys.stderr.write(f"ADAPTER_RESULT_CONSUMER: {message}\\n")
    sys.exit(1)

def _contained(candidate, roots, label):
    # Reject paths that resolve outside every approved root. Resolve both
    # sides first so symlinks and traversal cannot masquerade as containment;
    # commonpath is used instead of raw string prefixes.
    resolved = os.path.realpath(candidate)
    for root in roots:
        root_real = os.path.realpath(root)
        try:
            if resolved == root_real or os.path.commonpath([resolved, root_real]) == root_real:
                return resolved
        except ValueError:
            pass
    fail(f"declared {label} is outside outdir/work_dir: {candidate}")


result_name = "${result_name}"
try:
    with open(result_name, encoding="utf-8") as fh:
        envelope = yaml.safe_load(fh)
except (OSError, yaml.YAMLError) as exc:
    fail(f"could not parse {result_name}: {exc}")

if not isinstance(envelope, dict):
    fail(f"{result_name} is not a YAML mapping")

required_text = ["adapter", "pipeline", "pipeline_version", "run_id", "outdir", "work_dir"]
for key in required_text:
    value = envelope.get(key)
    if not isinstance(value, str) or not value.strip():
        fail(f"required field '{key}' is missing or empty")

required_fields = {
    "outputs": dict,
    "metadata": dict,
    "lifecycle": dict,
    "warnings": list,
    "errors": list,
    "command": list,
}
for key, expected in required_fields.items():
    if not isinstance(envelope.get(key), expected):
        fail(f"required field '{key}' is missing or not a {expected.__name__}")

if envelope["adapter_status"] not in ("OK", "ERROR"):
    fail(f"adapter_status must be 'OK' or 'ERROR', got {envelope['adapter_status']!r}")
if envelope["execution_status"] not in ("SUCCESS", "FAILED"):
    fail(f"execution_status must be 'SUCCESS' or 'FAILED', got {envelope['execution_status']!r}")

if "exit_code" not in envelope:
    fail("required field 'exit_code' is missing")
exit_code = envelope["exit_code"]
if exit_code is not None and not isinstance(exit_code, (int, float)):
    fail(f"exit_code must be numeric or null, got {exit_code!r}")

for stage, status in envelope["lifecycle"].items():
    if status not in ("SUCCESS", "FAILED", "NOT_IMPLEMENTED", "NOT_REACHED"):
        fail(f"lifecycle stage {stage!r} has invalid status {status!r}")

ok = envelope["adapter_status"] == "OK" and envelope["execution_status"] == "SUCCESS"
if ok:
    if exit_code is None or exit_code != 0:
        fail("SUCCESS envelope must carry exit_code 0")
    for root in (envelope["outdir"], envelope["work_dir"]):
        if not os.path.isdir(root):
            fail(f"declared artifact root does not exist: {root}")
    for key in ("run_metadata_path", "stdout_log", "stderr_log", "manifest_path", "plan_path"):
        value = envelope.get("metadata", {}).get(key)
        if isinstance(value, str) and value.strip() and not os.path.exists(value):
            fail(f"declared artifact path '{key}' does not exist: {value}")
    # normalized handoff: structural validation only (2G-B). The
    # normalize_outputs stage ran server-side; this consumer re-checks that
    # the declared handoff physically exists, then touches nothing inside it.
    # Containment is resolved through realpath/commonpath, so symlinks and
    # traversal cannot point validation or transport at an unrelated tree.
    normalized_root = envelope["outputs"].get("normalized_root")
    if isinstance(normalized_root, str) and normalized_root.strip():
        if not os.path.isdir(normalized_root):
            fail(f"declared normalized_root does not exist: {normalized_root}")
        normalized_root = _contained(
            normalized_root,
            [envelope["outdir"], envelope["work_dir"]],
            "normalized_root",
        )
        manifest = os.path.join(normalized_root, "run_manifest.yml")
        if not os.path.isfile(manifest):
            fail(f"declared normalized_root lacks its run_manifest.yml: {manifest}")
        # normalized_records is adapter-specific (funcscan emits it, mag does
        # not); validate structure and file references only when declared.
        normalized_records = envelope["outputs"].get("normalized_records")
        if normalized_records is not None:
            if not isinstance(normalized_records, dict):
                fail("outputs.normalized_records must be a mapping when declared")
            for capability, record in normalized_records.items():
                if not isinstance(record, dict):
                    fail(f"normalized_records entry {capability!r} must be a mapping")
                ref = record.get("records")
                if isinstance(ref, str) and ref.strip():
                    path = _contained(
                        os.path.join(normalized_root, ref),
                        [normalized_root],
                        f"normalized record {capability!r}",
                    )
                    if not os.path.isfile(path):
                        fail(f"normalized record file does not exist: {path}")

# 2G-C transport: copy a registerable FUNCScan handoff into this task and
# emit it with its identity manifest lines. Strict conditions guard the copy so
# a validated-but-unregisterable handoff produces an empty `normalized` emit
# rather than a fabricated record:
#   - the envelope must be a full SUCCESS (ok), and
#   - a declared normalized_root whose run_manifest declares nf-core/funcscan
#     and at least one sample (run-scoped requests group every sample in one
#     child run, so the manifest's samples list drives one handoff per sample).
# A combined (multi-sample) manifest is split into one registerable handoff
# per sample: a per-sample copy of the normalized root whose run_manifest.yml
# is rewritten to the canonical single-sample shape (top-level `stages`) the
# FUNCScan canonical builder consumes. A legacy single-sample manifest that
# already carries top-level `stages` passes through with the same shape.
# Identity comes from the handoff and is cross-checked against the envelope's
# own sample claims; no biological cell is read. The staged dir name is
# determined by the sample_id from the handoff itself (`<sample_id>.funcscan`),
# which names nothing but a lookup key for the canonical id-manifest.
if ok:
    normalized_root = envelope["outputs"].get("normalized_root")
    if isinstance(normalized_root, str) and normalized_root.strip():
        manifest_path = os.path.join(normalized_root, "run_manifest.yml")
        try:
            with open(manifest_path, encoding="utf-8") as fh:
                run_manifest = yaml.safe_load(fh)
        except (OSError, yaml.YAMLError) as exc:
            fail(f"cannot parse normalized handoff run_manifest.yml: {exc}")
        if not isinstance(run_manifest, dict):
            fail(f"normalized handoff run_manifest.yml is not a mapping: {manifest_path}")
        if run_manifest.get("pipeline") == "nf-core/funcscan":
            samples = run_manifest.get("samples")
            if not isinstance(samples, list) or not samples:
                fail("nf-core/funcscan normalized handoff must declare at least one "
                     f"sample in run_manifest.yml: {manifest_path}")
            for key in ("pipeline_version", "run_id"):
                value = run_manifest.get(key)
                if not isinstance(value, str) or not value.strip():
                    fail(f"nf-core/funcscan run_manifest.yml must declare a non-empty {key!r}: {manifest_path}")
            # envelope cross-checks whenever the envelope itself makes a claim
            told_ids = envelope.get("metadata", {}).get("sample_ids")
            if told_ids is None:
                told = envelope.get("metadata", {}).get("sample_id")
                told_ids = [told] if isinstance(told, str) and told else None
            output_samples = envelope["outputs"].get("samples")
            emitted = False
            for sample in samples:
                if not isinstance(sample, dict):
                    fail(f"nf-core/funcscan run_manifest.yml samples entry is not a mapping: {manifest_path}")
                sample_id = sample.get("sample_id")
                if not isinstance(sample_id, str) or not sample_id.strip():
                    fail(f"nf-core/funcscan run_manifest.yml declares an invalid sample_id: {manifest_path}")
                stages = sample.get("stages")
                if not isinstance(stages, dict):
                    # legacy single-sample manifest: per-sample stages live at
                    # the top level; never fall back for a multi-sample one.
                    if len(samples) != 1 or not isinstance(run_manifest.get("stages"), dict):
                        fail(f"nf-core/funcscan run_manifest.yml sample {sample_id!r} "
                             f"declares no per-sample stages: {manifest_path}")
                    stages = run_manifest["stages"]
                if isinstance(told_ids, list) and told_ids and sample_id not in told_ids:
                    fail(f"handoff sample {sample_id!r} contradicts the envelope's metadata sample claim {told_ids!r}")
                if isinstance(output_samples, list) and output_samples and sample_id not in output_samples:
                    fail(f"handoff sample {sample_id!r} contradicts the envelope's outputs.samples {output_samples!r}")
                handoff_name = f"{sample_id}.funcscan"
                shutil.copytree(normalized_root, os.path.join("normalized_handoffs", handoff_name))
                # rewrite the per-sample copy's manifest to the canonical
                # single-sample shape (top-level stages) the builder consumes
                per_sample_manifest = {
                    "pipeline": "nf-core/funcscan",
                    "pipeline_version": run_manifest.get("pipeline_version"),
                    "run_id": run_manifest.get("run_id"),
                    "samples": [{"sample_id": sample_id}],
                    "capabilities_normalized": run_manifest.get("capabilities_normalized", []),
                    "stages": stages,
                }
                with open(os.path.join("normalized_handoffs", handoff_name, "run_manifest.yml"), "w", encoding="utf-8") as fh:
                    yaml.safe_dump(per_sample_manifest, fh, sort_keys=False)
                with open("normalized_identity.tsv", "a", encoding="utf-8") as fh:
                    fh.write(f"{sample_id}\\t{handoff_name}\\n")
                emitted = True
            if not emitted:
                pass  # no registerable sample handoff emitted
        elif run_manifest.get("pipeline") == "nf-core/mag":
            # MAG05-C: the MAG05 sibling of the FUNCScan transport. Registered
            # only when the handoff is the registerable v1.1 shape (manifest
            # declares a mags list); a v1.0-era MAG handoff stays untransported,
            # exactly like the legacy envelope earlier milestones left alone.
            if run_manifest.get("manifest_version") != "1.1":
                pass  # legacy handoff: not a registerable MAG05-C transport
            elif "mags" not in run_manifest:
                pass  # no mags declared: nothing the MAG builder can register
            else:
                samples = run_manifest.get("samples")
                if not isinstance(samples, list) or len(samples) != 1:
                    fail("nf-core/mag normalized handoff must declare exactly one "
                         f"sample in run_manifest.yml: {manifest_path}")
                if not isinstance(samples[0], dict):
                    fail(f"nf-core/mag run_manifest.yml samples[0] is not a mapping: {manifest_path}")
                sample_id = samples[0].get("sample_id")
                if not isinstance(sample_id, str) or not sample_id.strip():
                    fail(f"nf-core/mag run_manifest.yml declares no sample_id: {manifest_path}")
                if not isinstance(run_manifest.get("mags"), list):
                    fail(f"nf-core/mag run_manifest.yml mags must be a list: {manifest_path}")
                for key in ("pipeline_version", "run_id"):
                    value = run_manifest.get(key)
                    if not isinstance(value, str) or not value.strip():
                        fail(f"nf-core/mag run_manifest.yml must declare a non-empty {key!r}: {manifest_path}")
                told_ids = envelope.get("metadata", {}).get("sample_ids")
                if told_ids is None:
                    told = envelope.get("metadata", {}).get("sample_id")
                    told_ids = [told] if isinstance(told, str) and told else None
                if isinstance(told_ids, list) and told_ids and sample_id not in told_ids:
                    fail(f"handoff sample {sample_id!r} contradicts the envelope's metadata sample claim {told_ids!r}")
                output_samples = envelope["outputs"].get("samples")
                if isinstance(output_samples, list) and output_samples and sample_id not in output_samples:
                    fail(f"handoff sample {sample_id!r} contradicts the envelope's outputs.samples {output_samples!r}")
                handoff_name = f"{sample_id}.mag"
                shutil.copytree(normalized_root, os.path.join("normalized_handoffs", handoff_name))
                with open("normalized_identity.tsv", "w", encoding="utf-8") as fh:
                    fh.write(f"{sample_id}\\t{handoff_name}\\n")
        elif run_manifest.get("pipeline") == "nf-core/taxprofiler":
            # Stage 2I: the TaxProfiler sibling of the FUNCScan transport.
            # A run-scoped taxprofiler request groups every sample in one
            # child run, so the manifest's samples list drives one handoff
            # per sample: a per-sample copy of the normalized root whose
            # run_manifest.yml is rewritten to the single-sample shape the
            # TaxProfiler canonical builder consumes. The records files
            # themselves carry a sample_id column and are copied verbatim
            # (no biological cell is read here); the builder filters rows by
            # the handoff's declared sample. Registered only when the handoff
            # is the v1.1 shape this adapter writes; anything else stays
            # untransported rather than half-registered.
            if run_manifest.get("manifest_version") != "1.1":
                pass  # not the registerable v1.1 shape: untransported
            else:
                samples = run_manifest.get("samples")
                if not isinstance(samples, list) or not samples:
                    fail("nf-core/taxprofiler normalized handoff must declare at "
                         f"least one sample in run_manifest.yml: {manifest_path}")
                for key in ("pipeline_version", "run_id"):
                    value = run_manifest.get(key)
                    if not isinstance(value, str) or not value.strip():
                        fail(f"nf-core/taxprofiler run_manifest.yml must declare a non-empty {key!r}: {manifest_path}")
                told_ids = envelope.get("metadata", {}).get("sample_ids")
                if told_ids is None:
                    told = envelope.get("metadata", {}).get("sample_id")
                    told_ids = [told] if isinstance(told, str) and told else None
                for sample in samples:
                    if not isinstance(sample, dict):
                        fail(f"nf-core/taxprofiler run_manifest.yml samples entry is not a mapping: {manifest_path}")
                    sample_id = sample.get("sample_id")
                    if not isinstance(sample_id, str) or not sample_id.strip():
                        fail(f"nf-core/taxprofiler run_manifest.yml declares an invalid sample_id: {manifest_path}")
                    stages = sample.get("stages")
                    if not isinstance(stages, dict) or not stages:
                        fail(f"nf-core/taxprofiler run_manifest.yml sample {sample_id!r} "
                             f"declares no stages map: {manifest_path}")
                    for stage, state in stages.items():
                        if state not in ("SUCCESS", "NO_HITS", "SKIPPED"):
                            fail(f"nf-core/taxprofiler run_manifest.yml sample {sample_id!r} "
                                 f"stage {stage!r} carries invalid state {state!r}")
                    if isinstance(told_ids, list) and told_ids and sample_id not in told_ids:
                        fail(f"handoff sample {sample_id!r} contradicts the envelope's metadata sample claim {told_ids!r}")
                    output_samples = envelope["outputs"].get("samples")
                    if isinstance(output_samples, list) and output_samples and sample_id not in output_samples:
                        fail(f"handoff sample {sample_id!r} contradicts the envelope's outputs.samples {output_samples!r}")
                    handoff_name = f"{sample_id}.taxprofiler"
                    handoff_path = os.path.join("normalized_handoffs", handoff_name)
                    shutil.copytree(normalized_root, handoff_path)
                    # One child run groups every sample, so the copied records
                    # files still carry the other samples' rows. Split them to
                    # this handoff's declared sample: the builder registers one
                    # sample per directory and refuses a cross-sample leak.
                    try:
                        per_sample_profiles = filter_handoff_records(
                            handoff_path, sample_id, run_manifest.get("profiles", [])
                        )
                    except HandoffError as exc:
                        fail(f"cannot split taxprofiler handoff for sample {sample_id!r}: {exc}")
                    per_sample_manifest = {
                        "manifest_version": run_manifest.get("manifest_version"),
                        "pipeline": "nf-core/taxprofiler",
                        "pipeline_version": run_manifest.get("pipeline_version"),
                        "run_id": run_manifest.get("run_id"),
                        "samples": [sample],
                        "databases": run_manifest.get("databases", []),
                        "profiles": per_sample_profiles,
                    }
                    with open(os.path.join("normalized_handoffs", handoff_name, "run_manifest.yml"), "w", encoding="utf-8") as fh:
                        yaml.safe_dump(per_sample_manifest, fh, sort_keys=False)
                    with open("normalized_identity.tsv", "a", encoding="utf-8") as fh:
                        fh.write(f"{sample_id}\\t{handoff_name}\\n")

shutil.copyfile(result_name, "adapter_result_validated.yml")

try:
    bundle = dispatch_bundle_dir(envelope["adapter"], envelope["run_id"])
except ValueError as exc:
    fail(str(exc))
os.makedirs(bundle, exist_ok=True)

# Transport the provenance artifact the envelope references, if any. The
# helper copies only the declared YAML, atomically, and reports every skip
# reason as a distinct status instead of fabricating a record. MAG/FUNCScan
# currently declare register_provenance NOT_IMPLEMENTED; taxprofiler declares
# outputs.provenance.path. The copied document keeps its own child run_id and
# session identity untouched, while the manifest records this envelope's
# adapter run_id separately.
provenance = publish_provenance(
    envelope,
    bundle,
    roots=[envelope["outdir"], envelope["work_dir"]],
    success=ok,
)

metadata = envelope.get("metadata", {})
declared_paths = {
    key: value
    for key, value in metadata.items()
    if key in ("run_metadata_path", "stdout_log", "stderr_log", "manifest_path", "plan_path")
    and isinstance(value, str)
    and value.strip()
}
artifacts = {
    "adapter": envelope["adapter"],
    "pipeline": envelope["pipeline"],
    "pipeline_version": envelope["pipeline_version"],
    "run_id": envelope["run_id"],
    "adapter_status": envelope["adapter_status"],
    "execution_status": envelope["execution_status"],
    "validated_status": "SUCCESS" if ok else "FAILED",
    "exit_code": exit_code,
    "outdir": envelope["outdir"],
    "work_dir": envelope["work_dir"],
    "declared_artifact_paths": declared_paths,
    "provenance": provenance,
}
with open("artifacts.yml", "w", encoding="utf-8") as fh:
    yaml.safe_dump(artifacts, fh, sort_keys=False)

for name in ("adapter_result_validated.yml", "artifacts.yml"):
    shutil.copyfile(name, os.path.join(bundle, name))
if os.path.isfile("normalized_identity.tsv"):
    shutil.copyfile("normalized_identity.tsv", os.path.join(bundle, "normalized_identity.tsv"))
if os.path.isdir("normalized_handoffs"):
    shutil.copytree(
        "normalized_handoffs",
        os.path.join(bundle, "normalized_handoffs"),
        dirs_exist_ok=True,
    )
PY
    """
}
