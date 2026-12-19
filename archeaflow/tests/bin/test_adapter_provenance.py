import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "bin"))
import adapter_provenance as prov  # noqa: E402


def _envelope(outdir, workdir, *, adapter="taxprofiler", run_id="tp-run-1", success=True):
    return {
        "adapter": adapter,
        "pipeline": f"nf-core/{adapter}",
        "pipeline_version": "1.0",
        "run_id": run_id,
        "adapter_status": "OK" if success else "ERROR",
        "execution_status": "SUCCESS" if success else "FAILED",
        "outdir": str(outdir),
        "work_dir": str(workdir),
        "outputs": {},
        "metadata": {},
        "lifecycle": {},
    }


def _with_declared(envelope, path, *, status="SUCCESS"):
    envelope["outputs"]["provenance"] = {"path": str(path), "status": status}
    envelope["metadata"]["provenance_path"] = str(path)
    return envelope


def test_publishes_declared_provenance_byte_identically(tmp_path):
    outdir = tmp_path / "adapter_out"
    workdir = tmp_path / "work"
    outdir.mkdir()
    workdir.mkdir()
    source = outdir / "provenance" / "taxprofiler_provenance.yml"
    source.parent.mkdir()
    source.write_text("schema: archeaflow.provenance_record\nrun_id: child-session\nstatus: SUCCESS\n")
    envelope = _with_declared(_envelope(outdir, workdir), source)
    (outdir / "provenance" / "keep.txt").write_text("existing\n")
    bundle = tmp_path / "bundle"

    result = prov.publish_provenance(envelope, str(bundle))

    published = bundle / "provenance" / "taxprofiler_provenance.yml"
    assert result["status"] == prov.PUBLISHED
    assert result["published_path"] == "provenance/taxprofiler_provenance.yml"
    assert published.read_bytes() == source.read_bytes()
    assert result["sha256"] == prov.hashlib.sha256(source.read_bytes()).hexdigest()
    assert result["size_bytes"] == source.stat().st_size
    assert result["adapter_run_id"] == "tp-run-1"
    assert not list((bundle / "provenance").glob("*.tmp"))
    assert (outdir / "provenance" / "keep.txt").read_text() == "existing\n"
    assert not (bundle / "provenance" / "keep.txt").exists()


def test_metadata_provenance_path_is_a_fallback(tmp_path):
    outdir = tmp_path / "adapter_out"
    workdir = tmp_path / "work"
    outdir.mkdir()
    workdir.mkdir()
    source = outdir / "provenance" / "p.yml"
    source.parent.mkdir()
    source.write_text("run_id: child\nstatus: SUCCESS\n")
    envelope = _envelope(outdir, workdir)
    envelope["metadata"]["provenance_path"] = str(source)

    result = prov.publish_provenance(envelope, str(tmp_path / "bundle"))

    assert result["status"] == prov.PUBLISHED
    assert (tmp_path / "bundle" / "provenance" / "p.yml").is_file()


@pytest.mark.parametrize("adapter", ["mag", "funcscan"])
def test_not_implemented_adapters_are_skipped_visibly(tmp_path, adapter):
    envelope = _envelope(tmp_path / "out", tmp_path / "work", adapter=adapter)
    envelope["lifecycle"] = {"register_provenance": "NOT_IMPLEMENTED"}

    result = prov.publish_provenance(envelope, str(tmp_path / "bundle"))

    assert result["status"] == prov.NOT_IMPLEMENTED
    assert result["published_path"] == ""
    assert not (tmp_path / "bundle" / "provenance").exists()


def test_not_reached_is_distinct_from_not_implemented(tmp_path):
    envelope = _envelope(tmp_path / "out", tmp_path / "work", adapter="mag")
    envelope["lifecycle"] = {"register_provenance": "NOT_REACHED"}

    result = prov.publish_provenance(envelope, str(tmp_path / "bundle"))

    assert result["status"] == prov.NOT_REACHED


def test_failed_execution_never_publishes_even_with_a_valid_file(tmp_path):
    outdir = tmp_path / "adapter_out"
    workdir = tmp_path / "work"
    outdir.mkdir()
    workdir.mkdir()
    source = outdir / "provenance" / "p.yml"
    source.parent.mkdir()
    source.write_text("status: SUCCESS\n")
    envelope = _with_declared(_envelope(outdir, workdir, success=False), source)

    result = prov.publish_provenance(envelope, str(tmp_path / "bundle"))

    assert result["status"] == prov.NOT_APPLICABLE
    assert not (tmp_path / "bundle" / "provenance" / "p.yml").exists()


def test_declared_failed_status_is_not_published(tmp_path):
    outdir = tmp_path / "adapter_out"
    workdir = tmp_path / "work"
    outdir.mkdir()
    workdir.mkdir()
    source = outdir / "provenance" / "p.yml"
    source.parent.mkdir()
    source.write_text("status: FAILED\n")
    envelope = _with_declared(_envelope(outdir, workdir), source, status="FAILED")

    result = prov.publish_provenance(envelope, str(tmp_path / "bundle"))

    assert result["status"] == prov.FAILED
    assert result["declared_status"] == "FAILED"
    assert result["published_path"] == ""


def test_missing_declared_file_is_recorded(tmp_path):
    outdir = tmp_path / "adapter_out"
    workdir = tmp_path / "work"
    outdir.mkdir()
    workdir.mkdir()
    envelope = _with_declared(_envelope(outdir, workdir), outdir / "provenance" / "absent.yml")

    result = prov.publish_provenance(envelope, str(tmp_path / "bundle"))

    assert result["status"] == prov.MISSING


def test_lifecycle_success_without_a_declared_path_is_missing(tmp_path):
    envelope = _envelope(tmp_path / "out", tmp_path / "work")
    envelope["lifecycle"] = {"register_provenance": "SUCCESS"}

    result = prov.publish_provenance(envelope, str(tmp_path / "bundle"))

    assert result["status"] == prov.MISSING


def test_outside_roots_is_rejected(tmp_path):
    outdir = tmp_path / "adapter_out"
    workdir = tmp_path / "work"
    outdir.mkdir()
    workdir.mkdir()
    external = tmp_path / "external" / "p.yml"
    external.parent.mkdir()
    external.write_text("run_id: x\n")
    envelope = _with_declared(_envelope(outdir, workdir), external)

    result = prov.publish_provenance(envelope, str(tmp_path / "bundle"))

    assert result["status"] == prov.REJECTED
    assert not (tmp_path / "bundle" / "provenance" / "p.yml").exists()


def test_oversized_file_is_rejected(tmp_path):
    outdir = tmp_path / "adapter_out"
    workdir = tmp_path / "work"
    outdir.mkdir()
    workdir.mkdir()
    source = outdir / "provenance" / "large.yml"
    source.parent.mkdir()
    source.write_text("run_id: x\npadding: " + "a" * prov.MAX_PROVENANCE_BYTES + "\n")
    envelope = _with_declared(_envelope(outdir, workdir), source)

    result = prov.publish_provenance(envelope, str(tmp_path / "bundle"))

    assert result["status"] == prov.REJECTED
    assert "limit" in result["reason"]
    assert not (tmp_path / "bundle" / "provenance" / "large.yml").exists()


@pytest.mark.parametrize("name,payload", [("p.txt", "run_id: x\n"), ("p.yml", "- not\n- a mapping\n"), ("p.yaml", "a: [unterminated\n")])
def test_non_yaml_or_non_mapping_is_invalid(tmp_path, name, payload):
    outdir = tmp_path / "adapter_out"
    workdir = tmp_path / "work"
    outdir.mkdir()
    workdir.mkdir()
    source = outdir / "provenance" / name
    source.parent.mkdir()
    source.write_text(payload)
    envelope = _with_declared(_envelope(outdir, workdir), source)

    result = prov.publish_provenance(envelope, str(tmp_path / "bundle"))

    assert result["status"] == prov.INVALID
    assert not (tmp_path / "bundle" / "provenance" / name).exists()


def test_combined_multi_adapter_case_keeps_statuses_distinct(tmp_path):
    cases = []

    tp_out = tmp_path / "taxprofiler_out"
    tp_work = tmp_path / "taxprofiler_work"
    tp_out.mkdir()
    tp_work.mkdir()
    tp_source = tp_out / "provenance" / "taxprofiler_provenance.yml"
    tp_source.parent.mkdir()
    tp_source.write_text("run_id: child-taxprofiler-session\nstatus: SUCCESS\n")
    cases.append(("taxprofiler", _with_declared(_envelope(tp_out, tp_work, adapter="taxprofiler"), tp_source)))

    for adapter in ("mag", "funcscan"):
        envelope = _envelope(tmp_path / f"{adapter}_out", tmp_path / f"{adapter}_work", adapter=adapter)
        envelope["lifecycle"] = {"register_provenance": "NOT_IMPLEMENTED"}
        cases.append((adapter, envelope))

    statuses = {}
    for adapter, envelope in cases:
        bundle = tmp_path / "bundles" / adapter
        statuses[adapter] = prov.publish_provenance(envelope, str(bundle))

    assert statuses["taxprofiler"]["status"] == prov.PUBLISHED
    assert statuses["mag"]["status"] == prov.NOT_IMPLEMENTED
    assert statuses["funcscan"]["status"] == prov.NOT_IMPLEMENTED
    assert (tmp_path / "bundles" / "taxprofiler" / "provenance" / "taxprofiler_provenance.yml").read_text() == (
        tp_source.read_text()
    )
    assert not (tmp_path / "bundles" / "mag" / "provenance").exists()
    assert not (tmp_path / "bundles" / "funcscan" / "provenance").exists()
