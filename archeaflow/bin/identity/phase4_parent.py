#!/usr/bin/env python3
"""Narrow parent-side CLI for the accepted Phase 4 publisher API.

This wrapper exists only to let a Nextflow process call the already-accepted
``phase4_publisher.publish_generation`` transaction. It reads explicit declared
paths from Phase 2 envelopes, ``execution_request.yml``, Phase 3 summaries, and
normalized MAG v1.1 handoffs; it never infers identity from filenames and never
implements a second publication transaction.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any, Mapping, Sequence

import yaml

import archeaflow_identity as af

_HELPER_DIR = str(Path(__file__).resolve().parent)
if _HELPER_DIR not in sys.path:
    sys.path.insert(0, _HELPER_DIR)

import phase3_identity as p3  # noqa: E402
import phase4_identity as p4  # noqa: E402
import phase4_publisher as pub  # noqa: E402


class Phase4ParentError(Exception):
    """Raised when a real Phase 2/Phase 3 observation cannot be published."""


def _canonical(document: Any) -> str:
    return af.canonical_json(document).decode("utf-8")


def _load_json(path: Path, label: str) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise Phase4ParentError(f"cannot read {label} JSON {path}: {exc}") from exc


def _load_yaml(path: Path, label: str) -> Any:
    try:
        return yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
        raise Phase4ParentError(f"cannot read {label} YAML {path}: {exc}") from exc


def _require_mapping(value: Any, label: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise Phase4ParentError(f"{label} must be a mapping")
    return value


def _require_text(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise Phase4ParentError(f"{label} must be non-empty text")
    return value.strip()


def _write_receipt(path: str | Path, payload: Mapping[str, Any]) -> None:
    destination = Path(path)
    destination.write_text(_canonical(payload) + "\n", encoding="utf-8")


def _expected_sequence_objects(
    object_bytes: Mapping[str, bytes], submitted_at: str
) -> tuple[dict[tuple[str, str], dict[str, str]], dict[str, bytes]]:
    """Build in-memory Phase 3 object evidence for candidate FASTA bytes.

    The returned normalized byte map is staged only in a temporary validation
    root; it is not written to the persistent identity root here.
    """
    expected: dict[tuple[str, str], dict[str, str]] = {}
    normalized_objects: dict[str, bytes] = {}
    for digest, raw in object_bytes.items():
        normalized, computed = p4.normalize_fasta_content(raw)
        if computed != digest:
            raise Phase4ParentError(
                f"candidate content digest {digest!r} disagrees with normalized bytes {computed!r}"
            )
        normalized_objects[digest] = normalized
        expected[(af.AF_FASTA_VERSION, digest)] = {
            "normalization_version": af.AF_FASTA_VERSION,
            "content_digest": digest,
            "object_path": f"v1/objects/{af.AF_FASTA_VERSION}/{digest}.fasta",
            "byte_size": str(len(normalized)),
            "identity_impl_version": af.IDENTITY_IMPL_VERSION,
            "created_at": submitted_at,
        }
    return expected, normalized_objects


def _prevalidate_candidates(
    *,
    work_root: Path,
    phase2_dir: Path,
    phase3_dir: Path,
    base_dir: str | None,
    candidates: Mapping[str, Any],
    expected_objects: Mapping[tuple[str, str], Mapping[str, str]],
    normalized_objects: Mapping[str, bytes],
) -> None:
    """Run publisher validation before any persistent Phase 3 object write.

    Candidate object bytes are staged in a temporary validation root so the
    accepted ``load_evidence`` implementation can verify them without creating
    persistent Phase 3 objects. Only real Phase 2/Phase 3 evidence is used for
    every other evidence class.
    """
    with tempfile.TemporaryDirectory(
        prefix="phase4-prevalidation-", dir=str(work_root)
    ) as temporary:
        validation_root = Path(temporary)
        object_dir = validation_root / "v1" / "objects" / af.AF_FASTA_VERSION
        object_dir.mkdir(parents=True, exist_ok=True)
        for digest, normalized in normalized_objects.items():
            (object_dir / f"{digest}.fasta").write_bytes(normalized)
        try:
            evidence = pub.load_evidence(
                root=validation_root,
                phase2_dir=phase2_dir,
                phase3_dir=phase3_dir,
                base_dir=base_dir,
            )
        except pub.Phase4PublisherError as exc:
            raise Phase4ParentError(f"Phase 4 evidence prevalidation failed: {exc}") from exc

        preflight_evidence = dict(evidence)
        preflight_evidence["sequence_objects"] = {
            **evidence["sequence_objects"],
            **dict(expected_objects),
        }
        try:
            tables = pub.build_candidate_tables(candidates, preflight_evidence)
            pub.validate_tables(tables, preflight_evidence)
        except pub.Phase4PublisherError as exc:
            raise Phase4ParentError(f"Phase 4 candidate prevalidation failed: {exc}") from exc


def _key(adapter: Any, run_id: Any) -> tuple[str, str]:
    return (_require_text(adapter, "adapter"), _require_text(run_id, "run_id"))


def _document_key(document: Mapping[str, Any], label: str) -> tuple[str, str]:
    adapter = document.get("adapter")
    run_id = document.get("run_id")
    envelope = document.get("identity_envelope")
    if isinstance(envelope, Mapping):
        adapter = adapter or envelope.get("adapter")
        run_id = run_id or envelope.get("run_id")
    try:
        return _key(adapter, run_id)
    except Phase4ParentError as exc:
        raise Phase4ParentError(f"{label} has no usable adapter/run_id: {exc}") from exc


def _index_documents(paths: Sequence[Any], label: str) -> dict[tuple[str, str], dict[str, Any]]:
    index: dict[tuple[str, str], dict[str, Any]] = {}
    for raw in paths:
        path = Path(raw).resolve()
        document = _require_mapping(_load_yaml(path, label), f"{label} {path}")
        key = _document_key(document, f"{label} {path}")
        if key in index:
            raise Phase4ParentError(
                f"duplicate {label} for adapter {key[0]!r} run_id {key[1]!r}"
            )
        record = dict(document)
        record["__path__"] = str(path)
        index[key] = record
    return index


def _request_entries(document: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    inputs = document.get("inputs")
    if isinstance(inputs, Mapping):
        return [inputs]
    if isinstance(inputs, Sequence) and not isinstance(inputs, (str, bytes)):
        result = []
        for index, entry in enumerate(inputs):
            if not isinstance(entry, Mapping):
                raise Phase4ParentError(f"execution request inputs[{index}] is not a mapping")
            result.append(entry)
        if not result:
            raise Phase4ParentError("execution request inputs must not be empty")
        return result
    raise Phase4ParentError("execution request inputs must be a mapping or list")


def _prepare_evidence_dir(
    work_root: Path,
    name: str,
    files: Sequence[Any],
    expected: Sequence[str],
) -> Path:
    destination = work_root / name
    if destination.exists():
        shutil.rmtree(destination)
    destination.mkdir(parents=True)
    for raw in files:
        source = Path(raw).resolve()
        if not source.is_file():
            raise Phase4ParentError(f"declared evidence file is missing: {source}")
        target = destination / source.name
        if target.exists():
            if target.read_bytes() != source.read_bytes():
                raise Phase4ParentError(
                    f"duplicate evidence basename with different bytes: {source.name}"
                )
            continue
        shutil.copyfile(source, target)
    missing = [filename for filename in expected if not (destination / filename).is_file()]
    if missing:
        raise Phase4ParentError(f"{name} is missing required evidence: {', '.join(missing)}")
    return destination


def _submitted_at(phase2_dir: Path, submission_id: str) -> str:
    rows = p3.read_tsv_rows(phase2_dir / "submission.tsv", af.SUBMISSION_SCHEMA)
    matches = [row for row in rows if row.get("submission_id") == submission_id]
    if len(matches) != 1:
        raise Phase4ParentError(f"expected exactly one submission row for {submission_id!r}")
    try:
        metadata = json.loads(matches[0]["creation_metadata"])
    except (KeyError, TypeError, json.JSONDecodeError) as exc:
        raise Phase4ParentError("submission creation_metadata is not canonical JSON") from exc
    value = metadata.get("submitted_at") if isinstance(metadata, Mapping) else None
    return _require_text(value, "submission creation_metadata.submitted_at")


def _check_sample(
    phase2_dir: Path,
    submission_id: str,
    sample_id: str,
    request_digest: str,
    params_digest: str,
) -> None:
    rows = p3.read_tsv_rows(phase2_dir / "submission_sample.tsv", af.SUBMISSION_SAMPLE_SCHEMA)
    matches = [
        row
        for row in rows
        if row.get("submission_id") == submission_id and row.get("sample_id") == sample_id
    ]
    if len(matches) != 1:
        raise Phase4ParentError(
            f"expected exactly one Phase 2 sample row for {submission_id}/{sample_id}"
        )
    row = matches[0]
    if row.get("request_digest") != request_digest:
        raise Phase4ParentError(f"request_digest conflicts with Phase 2 sample {sample_id!r}")
    if row.get("params_digest") != params_digest:
        raise Phase4ParentError(f"params_digest conflicts with Phase 2 sample {sample_id!r}")


def _contained(candidate: Path, root: Path) -> bool:
    try:
        resolved = candidate.resolve()
        root_real = root.resolve()
        return resolved == root_real or root_real in resolved.parents
    except OSError:
        return False


def _normalize_binner(value: Any, summary: Mapping[str, Any], context_row: Mapping[str, Any]) -> str:
    binner = _require_text(value, "MAG binner").lower()
    if binner not in p4.ALLOWED_BINNERS:
        raise Phase4ParentError(f"binner {binner!r} is not an allowed nf-core/mag 5.5.0 binner")
    evidence_names: set[str] = set()
    versions = summary.get("execution_evidence", {}).get("binner_versions", [])
    if isinstance(versions, Sequence) and not isinstance(versions, (str, bytes)):
        for entry in versions:
            if isinstance(entry, Sequence) and not isinstance(entry, (str, bytes)) and entry:
                evidence_names.add(str(entry[0]).strip().lower())
    declared = str(context_row.get("binner_versions") or "")
    if declared:
        try:
            pairs = af.parse_json_strict(declared.encode("utf-8"))
        except Exception:
            pairs = None
        if isinstance(pairs, Sequence) and not isinstance(pairs, (str, bytes)):
            for pair in pairs:
                if (isinstance(pair, Sequence) and not isinstance(pair, (str, bytes))
                        and pair):
                    evidence_names.add(str(pair[0]).strip().lower())
    if evidence_names and binner not in evidence_names:
        raise Phase4ParentError(
            f"binner {binner!r} is not supported by Phase 3 execution evidence "
            f"{sorted(evidence_names)!r}"
        )
    return binner


def _provenance_for_run(
    artifacts: Mapping[str, str], run_id: str
) -> Mapping[str, Any] | None:
    path = Path(artifacts["__path__"]).resolve()
    document = _require_mapping(_load_yaml(path, "adapter artifacts"), f"adapter artifacts {path}")
    provenance = document.get("provenance")
    if not isinstance(provenance, Mapping):
        return None
    status = str(provenance.get("status") or "")
    if status == "NOT_IMPLEMENTED" or status == "NOT_APPLICABLE":
        return None
    if status != "PUBLISHED":
        raise Phase4ParentError(
            f"MAG run {run_id!r} has provenance status {status!r}; raw SHA cannot be verified"
        )
    # adapter_provenance records the original absolute declared path and a
    # published copy path relative to its dispatch bundle. Reading the original
    # is authoritative; the transport digest below proves the copy agrees.
    candidates: list[Path] = []
    original = provenance.get("declared_path")
    if isinstance(original, str) and original.strip():
        candidates.append(Path(original).resolve())
    declared = _require_text(provenance.get("published_path"), "provenance published_path")
    published = Path(declared)
    candidates.append(
        published.resolve() if published.is_absolute() else (path.parent / published).resolve()
    )
    for candidate in candidates:
        if candidate.is_file():
            provenance_path = candidate
            break
    else:
        raise Phase4ParentError(f"declared provenance file is missing: {candidates[0]}")
    recorded_sha = provenance.get("sha256")
    if isinstance(recorded_sha, str) and recorded_sha.strip():
        if af.H_bytes(provenance_path.read_bytes()) != recorded_sha.strip():
            raise Phase4ParentError("published provenance copy disagrees with its transport digest")
    payload = _require_mapping(
        _load_yaml(provenance_path, "MAG provenance"), f"MAG provenance {provenance_path}"
    )
    if str(payload.get("run_id") or "") != run_id:
        raise Phase4ParentError("MAG provenance run_id does not match the Phase 3 run")
    if str(payload.get("adapter") or "mag") != "mag":
        raise Phase4ParentError("MAG provenance declares a non-MAG adapter")
    bins = payload.get("bins")
    if not isinstance(bins, Sequence) or isinstance(bins, (str, bytes)):
        raise Phase4ParentError("MAG provenance has no bins list")
    index: dict[tuple[str, str], Mapping[str, Any]] = {}
    for row in bins:
        if not isinstance(row, Mapping):
            raise Phase4ParentError("MAG provenance bins row is not a mapping")
        mag_id = _require_text(row.get("mag_id"), "provenance mag_id")
        sample_id = _require_text(row.get("sample_id"), "provenance sample_id")
        index[(sample_id, mag_id)] = row
    return {"bins": index, "path": str(provenance_path)}


def _load_manifest(path: Path) -> dict[str, Any]:
    document = _require_mapping(_load_json(path, "Phase 4 input manifest"), "input manifest")
    for key in ("phase2_files", "phase3_files", "requests", "envelopes", "artifacts",
                "phase3_summaries", "phase3_metadata", "handoffs"):
        value = document.get(key, [])
        if not isinstance(value, Sequence) or isinstance(value, (str, bytes)):
            raise Phase4ParentError(f"input manifest {key} must be a list")
    return document


def _publish(args: argparse.Namespace) -> dict[str, Any]:
    manifest = _load_manifest(Path(args.inputs).resolve())
    work_root = Path.cwd().resolve()
    phase2_dir = _prepare_evidence_dir(
        work_root, args.phase2_dir, manifest["phase2_files"],
        ("submission.tsv", "submission_sample.tsv", "canonical_sample_identity.tsv"),
    )
    phase3_dir = _prepare_evidence_dir(
        work_root, args.phase3_dir, manifest["phase3_files"],
        ("sequence_object.tsv", "assembly_attempt.tsv", "binning_attempt.tsv",
         "binning_context.tsv"),
    )
    root_path = p3.canonicalize_path(args.root, "identity_root", args.base_dir or None)

    envelopes: dict[tuple[str, str], dict[str, Any]] = {}
    for raw in manifest["envelopes"]:
        path = Path(raw).resolve()
        document = _require_mapping(_load_json(path, "identity envelope"), f"envelope {path}")
        key = _document_key(document, f"envelope {path}")
        if key in envelopes:
            raise Phase4ParentError(f"duplicate identity envelope for {key}")
        envelopes[key] = document

    requests = _index_documents(manifest["requests"], "execution request")
    artifacts = _index_documents(manifest["artifacts"], "adapter artifacts")
    submission_ids = {
        _require_text(document.get("submission_id"), "envelope submission_id")
        for document in envelopes.values()
    }
    if len(submission_ids) != 1:
        raise Phase4ParentError("Phase 4 requires exactly one submission_id across envelopes")
    submission_id = next(iter(submission_ids))
    submitted_at = _submitted_at(phase2_dir, submission_id)

    candidates: dict[str, list[dict[str, Any]]] = {
        "input_genomes": [],
        "mag_outputs": [],
        "failures": [],
    }
    audit: dict[str, list[dict[str, Any]]] = {
        "input_genomes": [],
        "mag_outputs": [],
        "failures": [],
    }
    object_bytes: dict[str, bytes] = {}
    seen_inputs: set[tuple[str, str, str]] = set()

    # ------------------------------------------------------------------
    # Phase 2 input genomes. The envelope's declared source_field selects the
    # exact request input entry; no basename or filename inference is used.
    # ------------------------------------------------------------------
    for (adapter, run_id), envelope in sorted(envelopes.items()):
        request = requests.get((adapter, run_id))
        if request is None:
            raise Phase4ParentError(f"no execution request for envelope {adapter}/{run_id}")
        entries = _request_entries(request)
        params_digest = _require_text(envelope.get("params_digest"), "envelope params_digest")
        samples = envelope.get("samples")
        if not isinstance(samples, Sequence) or isinstance(samples, (str, bytes)):
            raise Phase4ParentError("envelope samples must be a list")
        for sample in samples:
            sample = _require_mapping(sample, "envelope sample")
            sample_id = _require_text(sample.get("sample_id"), "envelope sample_id")
            request_digest = _require_text(sample.get("request_digest"), "sample request_digest")
            _check_sample(phase2_dir, submission_id, sample_id, request_digest, params_digest)
            inputs = sample.get("inputs", [])
            if not isinstance(inputs, Sequence) or isinstance(inputs, (str, bytes)):
                raise Phase4ParentError("envelope sample inputs must be a list")
            for observation in inputs:
                observation = _require_mapping(observation, "envelope input")
                source_field = _require_text(observation.get("source_field"), "input source_field")
                role = p4.SOURCE_FIELD_TO_ROLE.get(source_field)
                if role is None:
                    raise Phase4ParentError(f"unsupported envelope source_field {source_field!r}")
                slot_token = _require_text(observation.get("slot_token"), "input slot_token")
                entry_index = int(observation.get("entry_index", 1))
                if entry_index < 1 or entry_index > len(entries):
                    raise Phase4ParentError(
                        f"envelope entry_index {entry_index} is outside the declared request entries"
                    )
                declared_path = entries[entry_index - 1].get(source_field)
                if not isinstance(declared_path, str) or not declared_path.strip():
                    raise Phase4ParentError(
                        f"request entry {entry_index} has no declared {source_field!r} path"
                    )
                path = Path(declared_path)
                if not path.is_absolute():
                    # Dispatch writes its execution request inside its own task
                    # work directory; declared relative paths resolve against
                    # that exact document, never against a basename guess.
                    request_path = Path(request["__path__"]).resolve()
                    path = (request_path.parent / path).resolve()
                else:
                    path = path.resolve()
                if not path.is_file():
                    raise Phase4ParentError(f"declared input genome FASTA is missing: {path}")
                media_type = _require_text(observation.get("media_type"), "input media_type")

                # R1/R2 are observations, never genome records. They are
                # recorded in the audit view but intentionally omitted from the
                # publisher candidate document: Phase 2 gives both read lanes
                # the single-entry 'default' slot, while Phase 4 failure keys
                # include that slot, so forwarding them would be ambiguous.
                if role not in p4.ELIGIBLE_INPUT_ROLES:
                    audit["input_genomes"].append(
                        {
                            "submission_id": submission_id,
                            "sample_id": sample_id,
                            "role": role,
                            "source_field": source_field,
                            "slot_token": slot_token,
                            "declared_path": str(path),
                            "raw_sha256": af.H_bytes(path.read_bytes()),
                            "content_digest": "",
                            "skipped_reason": "ineligible role",
                        }
                    )
                    continue

                identity_key = (submission_id, sample_id, slot_token)
                if identity_key in seen_inputs:
                    raise Phase4ParentError(f"duplicate Phase 2 input slot {identity_key}")
                seen_inputs.add(identity_key)

                candidate: dict[str, Any] = {
                    "submission_id": submission_id,
                    "sample_id": sample_id,
                    "role": role,
                    "envelope_content_digest": _require_text(
                        observation.get("content_digest"), "input content_digest"
                    ),
                    "media_type": media_type,
                    "request_digest": request_digest,
                    "params_digest": params_digest,
                    "slot_token": slot_token,
                }
                audit_candidate = dict(candidate)
                audit_candidate["source_field"] = source_field
                audit_candidate["declared_path"] = str(path)
                if role in p4.ELIGIBLE_INPUT_ROLES:
                    expected_slot = "default" if role == "FASTA" else "assembly"
                    if slot_token != expected_slot:
                        raise Phase4ParentError(
                            f"Phase 4 publisher cannot validate indexed slot {slot_token!r}; "
                            f"expected {expected_slot!r} for role {role!r}"
                        )
                    raw = path.read_bytes()
                    if af.infer_media_type(raw) != media_type:
                        raise Phase4ParentError(
                            f"media_type {media_type!r} disagrees with declared FASTA bytes at {path}"
                        )
                    _, content_digest = p4.normalize_fasta_content(raw)
                    object_bytes[content_digest] = raw
                    candidate["fasta_bytes"] = raw
                    audit_candidate["raw_sha256"] = af.H_bytes(raw)
                    audit_candidate["content_digest"] = content_digest
                else:
                    audit_candidate["raw_sha256"] = ""
                    audit_candidate["content_digest"] = ""
                candidates["input_genomes"].append(candidate)
                audit["input_genomes"].append(audit_candidate)

    # ------------------------------------------------------------------
    # Phase 3 MAG outputs. Phase 3 summaries are matched to their metadata by
    # basename; handoff MAGs are matched by the adapter-declared run_id and
    # sample identity, never by genome IDs or filenames.
    # ------------------------------------------------------------------
    metadata_paths = [Path(raw).resolve() for raw in manifest["phase3_metadata"]]
    summary_paths = [Path(raw).resolve() for raw in manifest["phase3_summaries"]]
    summaries_by_name = {path.name: path for path in summary_paths}
    if len(summaries_by_name) != len(summary_paths):
        raise Phase4ParentError("duplicate Phase 3 summary basename")
    handoff_paths = [Path(raw).resolve() for raw in manifest["handoffs"]]

    for metadata_path in metadata_paths:
        # Phase 3 finalization emits aggregate reports, envelope copies, and
        # summary copies beside per-run attempt metadata. None of those is an
        # authoritative Phase 3 evidence record.
        name = metadata_path.name
        if (name in {"no_phase3.json", "phase3_run_summary.json"}
                or name.endswith(".envelope.json") or name.endswith(".summary.json")):
            continue
        metadata = _require_mapping(
            _load_json(metadata_path, "Phase 3 metadata"), f"Phase 3 metadata {metadata_path}"
        )
        if not isinstance(metadata.get("phase3"), Mapping):
            continue
        run_id = _require_text(metadata.get("run_id"), "Phase 3 metadata run_id")
        adapter = _require_text(metadata.get("adapter", "mag"), "Phase 3 metadata adapter")
        if adapter != "mag":
            continue
        summary_path = summaries_by_name.get(metadata_path.name)
        if summary_path is None:
            raise Phase4ParentError(f"no Phase 3 summary for metadata {metadata_path}")
        summary = _require_mapping(
            _load_json(summary_path, "Phase 3 summary"), f"Phase 3 summary {summary_path}"
        )
        envelope = envelopes.get(("mag", run_id))
        if envelope is None:
            raise Phase4ParentError(f"no identity envelope for MAG run {run_id!r}")
        request = requests.get(("mag", run_id))
        if request is None:
            raise Phase4ParentError(f"no execution request for MAG run {run_id!r}")
        if _require_text(summary.get("submission_id"), "summary submission_id") != submission_id:
            raise Phase4ParentError("Phase 3 summary submission_id disagrees with Phase 2")
        canonical_sample = _require_text(summary.get("sample_id"), "summary sample_id")
        envelope_samples = envelope.get("samples")
        if (not isinstance(envelope_samples, Sequence) or isinstance(envelope_samples, (str, bytes))
                or len(envelope_samples) != 1):
            raise Phase4ParentError("Phase 3 MAG identity requires exactly one envelope sample")
        envelope_sample = _require_mapping(envelope_samples[0], "MAG envelope sample")
        if str(envelope_sample.get("sample_id") or "") != canonical_sample:
            raise Phase4ParentError("Phase 3 summary sample_id disagrees with the canonical envelope")
        mag_request_digest = _require_text(
            envelope_sample.get("request_digest"), "MAG envelope sample request_digest"
        )
        mag_params_digest = _require_text(envelope.get("params_digest"), "MAG envelope params_digest")
        _check_sample(phase2_dir, submission_id, canonical_sample, mag_request_digest, mag_params_digest)
        declared_samples = {
            canonical_sample,
            str(envelope_sample.get("source_sample_id") or ""),
            *(str(item) for item in envelope_sample.get("request_sample_ids", []) or []),
        }

        binning = _require_mapping(summary.get("binning"), "Phase 3 binning summary")
        attempt_id = _require_text(binning.get("binning_attempt_id"), "binning_attempt_id")
        context_id = _require_text(binning.get("binning_context_id"), "binning_context_id")
        status = _require_text(binning.get("status"), "binning status").upper()
        if status not in p4.BINNING_STATUSES:
            raise Phase4ParentError(f"unsupported Phase 3 binning status {status!r}")

        attempt_rows = p3.read_tsv_rows(
            phase3_dir / "binning_attempt.tsv", p3.BINNING_ATTEMPT_SCHEMA
        )
        attempts = [row for row in attempt_rows if row.get("binning_attempt_id") == attempt_id]
        if len(attempts) != 1:
            raise Phase4ParentError(
                f"Phase 3 binning attempt {attempt_id!r} is absent or ambiguous"
            )
        attempt = attempts[0]
        if attempt.get("binning_context_id") != context_id:
            raise Phase4ParentError("Phase 3 summary binning_context_id disagrees with evidence")
        if attempt.get("sample_id") != canonical_sample:
            raise Phase4ParentError("Phase 3 attempt sample_id disagrees with the canonical sample")

        context_rows = p3.read_tsv_rows(
            phase3_dir / "binning_context.tsv", p3.BINNING_CONTEXT_SCHEMA
        )
        contexts = [row for row in context_rows if row.get("binning_context_id") == context_id]
        if len(contexts) != 1:
            raise Phase4ParentError(
                f"Phase 3 binning context {context_id!r} is absent or ambiguous"
            )
        context = contexts[0]

        matches = []
        for handoff in handoff_paths:
            manifest_path = handoff / "run_manifest.yml"
            if not manifest_path.is_file():
                continue
            document = _require_mapping(
                _load_yaml(manifest_path, "MAG handoff manifest"), f"MAG handoff {manifest_path}"
            )
            if str(document.get("run_id") or "") == run_id:
                matches.append((handoff, document))
        if len(matches) != 1:
            raise Phase4ParentError(
                f"expected exactly one MAG v1.1 handoff for run {run_id!r}, found {len(matches)}"
            )
        handoff_root, handoff_manifest = matches[0]
        if str(handoff_manifest.get("manifest_version") or "") != "1.1":
            raise Phase4ParentError("MAG handoff is not manifest_version 1.1")
        if str(handoff_manifest.get("pipeline") or "") != "nf-core/mag":
            raise Phase4ParentError("MAG handoff declares a non nf-core/mag pipeline")
        handoff_samples = handoff_manifest.get("samples")
        if (not isinstance(handoff_samples, Sequence) or isinstance(handoff_samples, (str, bytes))
                or len(handoff_samples) != 1):
            raise Phase4ParentError("MAG v1.1 handoff must declare exactly one sample")
        handoff_sample = _require_mapping(handoff_samples[0], "MAG handoff sample")
        handoff_sample_id = _require_text(handoff_sample.get("sample_id"), "MAG handoff sample_id")
        if handoff_sample_id not in declared_samples:
            raise Phase4ParentError(
                f"MAG handoff sample {handoff_sample_id!r} is not declared by the canonical envelope"
            )

        mags = handoff_manifest.get("mags", [])
        if not isinstance(mags, Sequence) or isinstance(mags, (str, bytes)):
            raise Phase4ParentError("MAG handoff mags must be a list")
        if status != "SUCCESS" and mags:
            raise Phase4ParentError(
                f"Phase 3 binning status {status!r} cannot publish handoff MAGs"
            )
        if status == "SUCCESS":
            expected_count = int(str(attempt.get("recovered_bin_count") or "0"))
            if len(mags) != expected_count:
                raise Phase4ParentError(
                    f"MAG handoff declares {len(mags)} bins but Phase 3 recovered {expected_count}"
                )
            artifact = artifacts.get(("mag", run_id))
            if artifact is None:
                raise Phase4ParentError(f"no adapter artifacts for MAG run {run_id!r}")
            provenance = _provenance_for_run(artifact, run_id)
            if provenance is None:
                raise Phase4ParentError(
                    f"MAG run {run_id!r} has no published provenance for raw-SHA validation"
                )
            provenance_bins = provenance["bins"]
            for entry in mags:
                entry = _require_mapping(entry, "MAG handoff entry")
                mag_id = _require_text(entry.get("mag_id"), "MAG mag_id")
                native_bin_id = _require_text(entry.get("native_bin_id"), "MAG native_bin_id")
                declared_sample = _require_text(entry.get("sample_id"), "MAG entry sample_id")
                if declared_sample != handoff_sample_id:
                    raise Phase4ParentError("MAG entry sample_id disagrees with handoff manifest")
                binner = _normalize_binner(entry.get("binner"), summary, context)
                relative = _require_text(entry.get("fasta"), "MAG fasta")
                declared = Path(relative)
                if declared.is_absolute():
                    raise Phase4ParentError("MAG handoff fasta must be relative to the handoff root")
                fasta_path = (handoff_root / declared).resolve()
                if not _contained(fasta_path, handoff_root):
                    raise Phase4ParentError(f"MAG fasta escapes its handoff root: {relative!r}")
                if not fasta_path.is_file():
                    raise Phase4ParentError(f"declared MAG fasta is missing: {fasta_path}")
                raw = fasta_path.read_bytes()
                raw_sha = af.H_bytes(raw)
                provenance_row = provenance_bins.get((handoff_sample_id, mag_id))
                if provenance_row is None:
                    raise Phase4ParentError(
                        f"MAG {mag_id!r} is absent from the published provenance record"
                    )
                if str(provenance_row.get("sha256") or "") != raw_sha:
                    raise Phase4ParentError(
                        f"raw SHA provenance conflicts for MAG {mag_id!r}"
                    )
                if str(provenance_row.get("size_bytes") or "") != str(len(raw)):
                    raise Phase4ParentError(
                        f"byte-size provenance conflicts for MAG {mag_id!r}"
                    )
                if str(provenance_row.get("fasta") or "") != relative:
                    raise Phase4ParentError(
                        f"declared FASTA path provenance conflicts for MAG {mag_id!r}"
                    )
                if str(provenance_row.get("native_bin_id") or "") != native_bin_id:
                    raise Phase4ParentError(
                        f"native bin provenance conflicts for MAG {mag_id!r}"
                    )
                if str(provenance_row.get("binner") or "").strip().lower() != binner:
                    raise Phase4ParentError(f"binner provenance conflicts for MAG {mag_id!r}")
                _, content_digest = p4.normalize_fasta_content(raw)
                object_bytes[content_digest] = raw
                candidate = {
                    "submission_id": submission_id,
                    "binning_attempt_id": attempt_id,
                    "mag_id": mag_id,
                    "native_bin_id": native_bin_id,
                    "binner": binner,
                    "fasta_bytes": raw,
                    "binner_evidence": {
                        "binning_attempt_id": attempt_id,
                        "binning_context_id": context_id,
                        "binner": binner,
                        "native_bin_id": native_bin_id,
                    },
                }
                candidates["mag_outputs"].append(candidate)
                audit_candidate = {
                    key: value for key, value in candidate.items() if key != "fasta_bytes"
                }
                audit_candidate["declared_path"] = str(fasta_path)
                audit_candidate["raw_sha256"] = raw_sha
                audit_candidate["content_digest"] = content_digest
                audit["mag_outputs"].append(audit_candidate)

    # ------------------------------------------------------------------
    # An empty candidate set is a successful no-op. It must not create a
    # generation, create CURRENT, change an existing CURRENT, or register any
    # Phase 3 sequence object.
    # ------------------------------------------------------------------
    if not any(candidates.values()):
        receipt = {
            "command": "publish-generation",
            "status": "noop",
            "reason": "no_phase4_candidates",
            "submission_id": submission_id,
            "candidate_counts": {name: len(rows) for name, rows in candidates.items()},
            "current_pointer": "unchanged",
        }
        _write_receipt(args.output, receipt)
        if args.candidates_output:
            _write_receipt(args.candidates_output, audit)
        return receipt

    # ------------------------------------------------------------------
    # Validate every candidate against real publisher evidence before any
    # persistent Phase 3 object registration. The expected object rows exist
    # only in memory here; publish_generation() independently revalidates the
    # final evidence inside its accepted locked transaction.
    # ------------------------------------------------------------------
    expected_objects, normalized_objects = _expected_sequence_objects(
        object_bytes, submitted_at
    )
    _prevalidate_candidates(
        work_root=work_root,
        phase2_dir=phase2_dir,
        phase3_dir=phase3_dir,
        base_dir=args.base_dir or None,
        candidates=candidates,
        expected_objects=expected_objects,
        normalized_objects=normalized_objects,
    )

    # ------------------------------------------------------------------
    # After successful prevalidation, register candidate bytes as Phase 3
    # sequence objects. Existing Phase 3 rows are authoritative and are never
    # rewritten.
    # ------------------------------------------------------------------
    sequence_path = phase3_dir / "sequence_object.tsv"
    existing_rows = p3.read_tsv_rows(sequence_path, p3.SEQUENCE_OBJECT_SCHEMA)
    known_digests = {row.get("content_digest") for row in existing_rows}
    new_rows = []
    for content_digest, raw in sorted(object_bytes.items()):
        # Always publish/reuse the bytes: an existing Phase 3 row is only
        # authoritative if its object is still present and byte-identical.
        info = p3.publish_sequence_object(root_path, raw)
        if content_digest in known_digests:
            continue
        new_rows.append(
            {
                "normalization_version": info["normalization_version"],
                "content_digest": info["content_digest"],
                "object_path": info["object_path"],
                "byte_size": str(info["byte_size"]),
                "identity_impl_version": af.IDENTITY_IMPL_VERSION,
                "created_at": submitted_at,
            }
        )
    if new_rows:
        p3.upsert_tsv_rows(sequence_path, p3.SEQUENCE_OBJECT_SCHEMA, new_rows)

    result = pub.publish_generation(
        root=args.root,
        phase2_dir=str(phase2_dir),
        phase3_dir=str(phase3_dir),
        work_dir=args.work_dir,
        output_dir=args.output_dir,
        candidates=candidates,
        base_dir=args.base_dir or None,
    )
    Path(args.output).write_text(_canonical(result) + "\n", encoding="utf-8")
    if args.candidates_output:
        Path(args.candidates_output).write_text(_canonical(audit) + "\n", encoding="utf-8")
    return result


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["publish-generation"])
    parser.add_argument("--inputs", required=True)
    parser.add_argument("--root", required=True)
    parser.add_argument("--base-dir", default="")
    parser.add_argument("--work-dir", required=True)
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--phase2-dir", default="phase2_input")
    parser.add_argument("--phase3-dir", default="phase3_input")
    parser.add_argument("--output", required=True)
    parser.add_argument("--candidates-output", default="")
    parser.add_argument("--failure-output", default="")
    args = parser.parse_args(argv)
    try:
        _publish(args)
    except Exception as exc:
        receipt = {
            "command": "publish-generation",
            "status": "failed",
            "error_type": type(exc).__name__,
            "error": str(exc),
            "phase3_rollback": "not_performed",
            "phase4_partial_publication": False,
            "phase4_publication": "not_partially_published",
        }
        if args.failure_output:
            try:
                _write_receipt(args.failure_output, receipt)
            except OSError as write_exc:
                sys.stderr.write(
                    f"ARCHEAFLOW_PHASE4_PUBLISH: cannot write failure receipt: {write_exc}\n"
                )
        sys.stderr.write(f"ARCHEAFLOW_PHASE4_PUBLISH: {exc}\n")
        sys.stderr.write(
            "ARCHEAFLOW_PHASE4_PUBLISH: Phase 3 evidence was not rolled back; "
            "Phase 4 was not partially published.\n"
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
