import json
import sys
from pathlib import Path

import pytest
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "bin"))
import adapter_stub  # noqa: E402


def _mag_request(run_id="mag-sampleA-1", sample_id="sampleA"):
    return {
        "pipeline": "nf-core/mag",
        "pipeline_version": "5.5.0",
        "run_id": run_id,
        "inputs": {
            "sample_id": sample_id,
            "input_mode": "raw_reads",
            "short_reads_1": "R1.fastq",
            "short_reads_2": "R2.fastq",
        },
        "parameters": {"assembler": "spades", "binning_tools": ["metabat2"]},
    }


def _funcscan_request(run_id="funcscan-run-1"):
    return {
        "pipeline": "nf-core/funcscan",
        "pipeline_version": "4.0.0",
        "run_id": run_id,
        "inputs": [
            {"sample_id": "sample1", "input_mode": "genome", "fasta": "sample1.fa"},
            {"sample_id": "sample2", "input_mode": "genome", "fasta": "sample2.fa"},
        ],
        "parameters": {
            "run_amp_screening": True,
            "run_arg_screening": True,
            "run_bgc_screening": False,
            "run_cazyme_screening": False,
        },
    }


def _load(path):
    with open(path, encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def test_mag_stub_writes_contract_valid_handoff(tmp_path):
    bundle = adapter_stub.write_dispatch_stub("mag", _mag_request(), str(tmp_path))
    bundle_path = tmp_path / bundle
    assert bundle == "dispatch_bundle/mag/mag-sampleA-1-" + bundle.rsplit("-", 1)[1]
    assert (bundle_path / "execution_request.yml").is_file()
    assert (bundle_path / "adapter_result.yml").is_file()

    envelope = _load(bundle_path / "adapter_result.yml")
    assert envelope["adapter"] == "mag"
    assert envelope["adapter_status"] == "OK"
    assert envelope["execution_status"] == "SUCCESS"
    assert envelope["metadata"]["sample_id"] == "sampleA"
    assert envelope["metadata"]["stub_generated"] is True
    assert envelope["outputs"]["samples"] == ["sampleA"]

    root = Path(envelope["outputs"]["normalized_root"])
    manifest = _load(root / "run_manifest.yml")
    assert manifest["manifest_version"] == "1.1"
    assert manifest["pipeline"] == "nf-core/mag"
    assert manifest["run_id"] == "mag-sampleA-1"
    assert manifest["stub_generated"] is True
    assert manifest["samples"] == [{"sample_id": "sampleA"}]
    assert manifest["mags"][0]["mag_id"] == "stub-sampleA-MAG1"
    fasta = root / manifest["mags"][0]["fasta"]
    assert fasta.is_file()
    assert fasta.stat().st_size > 0


def test_funcscan_stub_preserves_all_samples_and_capabilities(tmp_path):
    bundle = adapter_stub.write_dispatch_stub(
        "funcscan", _funcscan_request(), str(tmp_path)
    )
    bundle_path = tmp_path / bundle
    envelope = _load(bundle_path / "adapter_result.yml")
    assert envelope["adapter"] == "funcscan"
    assert envelope["metadata"]["sample_ids"] == ["sample1", "sample2"]
    assert envelope["outputs"]["samples"] == ["sample1", "sample2"]

    root = Path(envelope["outputs"]["normalized_root"])
    manifest = _load(root / "run_manifest.yml")
    assert manifest["pipeline"] == "nf-core/funcscan"
    assert manifest["capabilities_normalized"] == ["amp", "arg"]
    assert [sample["sample_id"] for sample in manifest["samples"]] == [
        "sample1",
        "sample2",
    ]
    assert manifest["samples"][0]["stages"]["amp"] == {
        "state": "SKIPPED",
        "normalized": False,
    }


def test_stub_is_deterministic_and_distinct_per_run_id(tmp_path):
    first = adapter_stub.write_dispatch_stub("mag", _mag_request("run-a"), str(tmp_path))
    second = adapter_stub.write_dispatch_stub("mag", _mag_request("run-a"), str(tmp_path))
    third = adapter_stub.write_dispatch_stub("mag", _mag_request("run-b"), str(tmp_path))
    assert first == second
    assert first != third


def test_stub_rejects_pipeline_adapter_mismatch(tmp_path):
    request = _mag_request()
    request["pipeline"] = "nf-core/funcscan"
    with pytest.raises(adapter_stub.StubError):
        adapter_stub.write_dispatch_stub("mag", request, str(tmp_path))


def test_stub_cli_reports_invalid_request(tmp_path):
    request_file = tmp_path / "request.json"
    request_file.write_text(json.dumps({"pipeline": "nf-core/mag"}), encoding="utf-8")
    result = adapter_stub.main(
        [
            "--adapter",
            "mag",
            "--request-json-file",
            str(request_file),
            "--work-dir",
            str(tmp_path),
        ]
    )
    assert result == 1
