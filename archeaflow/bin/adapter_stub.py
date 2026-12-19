#!/usr/bin/env python3
import argparse
import json
import os
import shutil
import sys

import yaml

from adapter_dispatch_paths import bundle_dir as dispatch_bundle_dir
from adapter_dispatch_paths import sanitize_component


class StubError(ValueError):
    pass


def _mapping(value, field):
    if not isinstance(value, dict):
        raise StubError(f"{field} must be a mapping")
    return value


def _text(value, field):
    if not isinstance(value, str) or not value.strip():
        raise StubError(f"{field} is missing or empty")
    return value.strip()


def _sample_ids(adapter, inputs):
    if adapter == "mag":
        inputs = _mapping(inputs, "inputs")
        return [_text(inputs.get("sample_id"), "inputs.sample_id")]
    if adapter in ("funcscan", "taxprofiler"):
        if isinstance(inputs, dict):
            return [_text(inputs.get("sample_id"), "inputs.sample_id")]
        if not isinstance(inputs, list) or not inputs:
            raise StubError(f"inputs must be a non-empty list for {adapter}")
        sample_ids = []
        for index, entry in enumerate(inputs):
            entry = _mapping(entry, f"inputs[{index}]")
            sample_ids.append(_text(entry.get("sample_id"), f"inputs[{index}].sample_id"))
        return sample_ids
    raise StubError(f"unsupported stub adapter: {adapter!r}")


def _capabilities(parameters):
    parameters = _mapping(parameters, "parameters")
    capabilities = []
    for flag, capability in (
        ("run_amp_screening", "amp"),
        ("run_arg_screening", "arg"),
        ("run_bgc_screening", "bgc"),
    ):
        if parameters.get(flag) is True:
            capabilities.append(capability)
    return capabilities


def _write_yaml(path, value):
    with open(path, "w", encoding="utf-8") as fh:
        yaml.safe_dump(value, fh, sort_keys=False)


def _write_fasta(path, value):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(value)


def write_dispatch_stub(adapter, request, work_dir):
    adapter = _text(adapter, "adapter")
    request = _mapping(request, "request")
    pipeline = _text(request.get("pipeline"), "pipeline")
    pipeline_version = _text(request.get("pipeline_version"), "pipeline_version")
    run_id = _text(request.get("run_id"), "run_id")
    parameters = _mapping(request.get("parameters"), "parameters")
    sample_ids = _sample_ids(adapter, request.get("inputs"))
    if adapter == "mag" and pipeline != "nf-core/mag":
        raise StubError(f"adapter mag requires pipeline nf-core/mag, got {pipeline!r}")
    if adapter == "funcscan" and pipeline != "nf-core/funcscan":
        raise StubError(f"adapter funcscan requires pipeline nf-core/funcscan, got {pipeline!r}")
    if adapter == "taxprofiler" and pipeline != "nf-core/taxprofiler":
        raise StubError(f"adapter taxprofiler requires pipeline nf-core/taxprofiler, got {pipeline!r}")

    work_dir = os.path.abspath(work_dir)
    outdir = os.path.join(work_dir, "stub_adapter_out")
    normalized_root = os.path.join(work_dir, "stub_normalized")
    os.makedirs(outdir, exist_ok=True)
    os.makedirs(normalized_root, exist_ok=True)

    execution_request = dict(request)
    execution_request["execution"] = {
        "work_dir": work_dir,
        "outdir": outdir,
        "profile": "stub",
        "resume": False,
        "container_engine": "stub",
    }
    _write_yaml(os.path.join(work_dir, "execution_request.yml"), execution_request)

    if adapter == "funcscan":
        capabilities = _capabilities(parameters)
        stages = {
            capability: {"state": "SKIPPED", "normalized": False}
            for capability in ("amp", "arg", "bgc")
        }
        manifest = {
            "pipeline": "nf-core/funcscan",
            "pipeline_version": pipeline_version,
            "run_id": run_id,
            "samples": [
                {"sample_id": sample_id, "stages": stages}
                for sample_id in sample_ids
            ],
            "capabilities_normalized": capabilities,
            "stub_generated": True,
        }
        outputs = {
            "normalized_root": normalized_root,
            "samples": sample_ids,
        }
    elif adapter == "taxprofiler":
        # Stub-generated TaxProfiler v1.1 handoff: one synthetic records row
        # per (sample, taxon) so every per-sample transport copy can register
        # its own sample without a cross-sample leak, and non-zero counts so
        # the declared SUCCESS stages agree with the transcribed evidence.
        profiles_meta = []
        for tool, db_name in (("kraken2", "stub_k2b_db"), ("bracken", "stub_k2b_db")):
            key = f"{tool}__{db_name}"
            records_rel = os.path.join("profiles", f"{key}.records.tsv")
            evidence_rel = os.path.join("evidence", "taxpasta", f"{tool}_{db_name}.tsv")
            os.makedirs(os.path.join(normalized_root, os.path.dirname(records_rel)), exist_ok=True)
            os.makedirs(os.path.join(normalized_root, os.path.dirname(evidence_rel)), exist_ok=True)
            semantics = "classified_reads" if tool == "kraken2" else "estimated_reads"
            with open(os.path.join(normalized_root, records_rel), "w", encoding="utf-8") as fh:
                fh.write("sample_id\ttool\tdb_name\ttaxon_id\tcount\tcount_semantics\t"
                         "run_id\tpipeline\tpipeline_version\tsource_file\n")
                for sample_id in sample_ids:
                    fh.write(f"{sample_id}\t{tool}\t{db_name}\t1307714\t10\t{semantics}\t"
                             f"{run_id}\t{pipeline}\t{pipeline_version}\t{evidence_rel}\n")
            with open(os.path.join(normalized_root, evidence_rel), "w", encoding="utf-8") as fh:
                fh.write("taxonomy_id\t" + "\t".join(sample_ids) + "\n1307714\t"
                         + "\t".join("10" for _ in sample_ids) + "\n")
            profiles_meta.append(
                {
                    "tool": tool,
                    "db_name": db_name,
                    "count_semantics": semantics,
                    "state": "SUCCESS",
                    "records": records_rel,
                    "evidence": evidence_rel,
                    "count": len(sample_ids),
                }
            )
        manifest = {
            "manifest_version": "1.1",
            "pipeline": "nf-core/taxprofiler",
            "pipeline_version": pipeline_version,
            "run_id": run_id,
            "samples": [
                {
                    "sample_id": sample_id,
                    "run_accession": sample_id,
                    "run_accession_source": "parent-assigned",
                    "stages": {"kraken2": "SUCCESS", "bracken": "SUCCESS"},
                }
                for sample_id in sample_ids
            ],
            "databases": [
                {"tool": "kraken2", "db_name": "stub_k2b_db", "db_params": "", "db_type": "short"},
                {"tool": "bracken", "db_name": "stub_k2b_db", "db_params": "", "db_type": "short"},
            ],
            "profiles": profiles_meta,
            "stub_generated": True,
        }
        outputs = {
            "normalized_root": normalized_root,
            "samples": sample_ids,
        }
    else:
        sample_component = sanitize_component(sample_ids[0], "sample_id")
        mag_id = f"stub-{sample_component}-MAG1"
        fasta_rel = os.path.join("bins", sample_component, f"{mag_id}.fa")
        _write_fasta(
            os.path.join(normalized_root, fasta_rel),
            f">{mag_id}\nNNNNNNNNNNNNNNNNNNNN\n",
        )
        manifest = {
            "manifest_version": "1.1",
            "pipeline": "nf-core/mag",
            "pipeline_version": pipeline_version,
            "run_id": run_id,
            "samples": [{"sample_id": sample_ids[0]}],
            "mags": [
                {
                    "mag_id": mag_id,
                    "sample_id": sample_ids[0],
                    "binner": "stub",
                    "native_bin_id": "1",
                    "fasta": fasta_rel,
                }
            ],
            "stub_generated": True,
        }
        outputs = {
            "normalized_root": normalized_root,
            "samples": [sample_ids[0]],
        }
    _write_yaml(os.path.join(normalized_root, "run_manifest.yml"), manifest)

    envelope = {
        "adapter": adapter,
        "pipeline": pipeline,
        "pipeline_version": pipeline_version,
        "run_id": run_id,
        "adapter_status": "OK",
        "execution_status": "SUCCESS",
        "exit_code": 0,
        "outdir": outdir,
        "work_dir": work_dir,
        "outputs": outputs,
        "warnings": ["stub-generated synthetic envelope; not biological data"],
        "errors": [],
        "command": ["stub"],
        "metadata": {
            "adapter": adapter,
            "module": "stub",
            "run_id": run_id,
            "stub_generated": True,
        },
        "lifecycle": {
            "validate_input": "SUCCESS",
            "validate_parameters": "SUCCESS",
            "plan": "SUCCESS",
            "stage_inputs": "SUCCESS",
            "execute": "SUCCESS",
            "collect_outputs": "SUCCESS",
            "validate_outputs": "NOT_IMPLEMENTED",
            "normalize_outputs": "SUCCESS",
            "register_provenance": "NOT_IMPLEMENTED",
        },
    }
    if adapter == "mag":
        envelope["metadata"]["sample_id"] = sample_ids[0]
    else:
        envelope["metadata"]["sample_ids"] = sample_ids
    _write_yaml(os.path.join(work_dir, "adapter_result.yml"), envelope)

    bundle = dispatch_bundle_dir(adapter, run_id)
    bundle_path = os.path.join(work_dir, bundle)
    os.makedirs(bundle_path, exist_ok=True)
    shutil.copyfile(
        os.path.join(work_dir, "execution_request.yml"),
        os.path.join(bundle_path, "execution_request.yml"),
    )
    shutil.copyfile(
        os.path.join(work_dir, "adapter_result.yml"),
        os.path.join(bundle_path, "adapter_result.yml"),
    )
    with open(os.path.join(work_dir, "dispatch_dir.txt"), "w", encoding="utf-8") as fh:
        fh.write(bundle + "\n")
    return bundle


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--adapter", required=True)
    parser.add_argument("--request-json-file", required=True)
    parser.add_argument("--work-dir", required=True)
    args = parser.parse_args(argv)
    try:
        with open(args.request_json_file, encoding="utf-8") as fh:
            request = json.load(fh)
        bundle = write_dispatch_stub(args.adapter, request, args.work_dir)
    except (OSError, ValueError, StubError) as exc:
        sys.stderr.write(f"ADAPTER_DISPATCH_STUB: {exc}\n")
        return 1
    print(bundle)
    return 0


if __name__ == "__main__":
    sys.exit(main())
