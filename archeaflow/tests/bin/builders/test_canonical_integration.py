"""
Tests for the B1 identity manifest and the B5 QC gate policy.

B1: inside Nextflow the builders receive files staged under opaque,
run-specific names, so identity must come from the workflow's `meta` map
via a genome-id manifest — never from the staged filename. These tests
stage files under deliberately meaningless names to prove that.

B5: `pass` is an explicit policy read from qc_thresholds.yml, not a
derivation from the MIMAG band.
"""

import subprocess
import sys
from pathlib import Path

import pandas as pd
import pytest
import yaml

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "bin" / "builders"))
sys.path.insert(0, str(REPO / "bin" / "parsers"))

from builder_common import iter_sample_files, load_id_manifest  # noqa: E402
import build_qc_table

FIXTURES = Path(__file__).resolve().parent / "test_data"


# --- B1: identity comes from meta, not filenames ---------------------------

def _stage(tmp_path, staged_name):
    """Stage a fixture .faa under an arbitrary name, as Nextflow would."""
    staged = tmp_path / "prodigal_faa"
    staged.mkdir(exist_ok=True)
    target = staged / staged_name
    target.write_bytes((FIXTURES / "prodigal" / "sample1.faa").read_bytes())
    return staged


def test_manifest_identity_overrides_the_staged_filename(tmp_path):
    staged = _stage(tmp_path, "abc123.faa")
    manifest = tmp_path / "ids.tsv"
    manifest.write_text("GCA_900110615\tabc123.faa\n")
    out = tmp_path / "protein_table.tsv"

    subprocess.run(
        [sys.executable, str(REPO / "bin" / "builders" / "build_protein_table.py"),
         "--faa-dir", str(staged), "--id-manifest", str(manifest), "-o", str(out)],
        check=True,
    )
    df = pd.read_csv(out, sep="\t", dtype=str)
    assert set(df.genome_id) == {"GCA_900110615"}
    assert "abc123" not in out.read_text()


def test_staged_file_missing_from_manifest_is_an_error_not_a_guess(tmp_path):
    staged = _stage(tmp_path, "unlisted.faa")
    manifest = tmp_path / "ids.tsv"
    manifest.write_text("GCA_900110615\tsomething_else.faa\n")

    with pytest.raises(ValueError, match="not listed in the genome-id manifest"):
        iter_sample_files(str(staged), "*.faa", [".faa"],
                          id_manifest=load_id_manifest(str(manifest)))


def test_without_a_manifest_the_filename_convention_still_works(tmp_path):
    # Standalone/CLI use must keep working — the manifest is for the
    # in-pipeline path only.
    staged = _stage(tmp_path, "sample1.faa")
    files = iter_sample_files(str(staged), "*.faa", [".faa"])
    assert set(files) == {"sample1"}


def test_manifest_rejects_an_ambiguous_staged_name(tmp_path):
    manifest = tmp_path / "ids.tsv"
    manifest.write_text("GENOME_A\tx.faa\nGENOME_B\tx.faa\n")
    with pytest.raises(ValueError, match="identity is ambiguous"):
        load_id_manifest(str(manifest))


def test_manifest_rejects_malformed_lines(tmp_path):
    manifest = tmp_path / "ids.tsv"
    manifest.write_text("GENOME_A,x.faa\n")   # comma, not tab
    with pytest.raises(ValueError, match="expected 2 tab-separated columns"):
        load_id_manifest(str(manifest))


def test_manifest_identity_is_stable_across_staging_names(tmp_path):
    # The property that matters under Nextflow: the same genome staged
    # under different opaque names on two runs must produce byte-identical
    # canonical output.
    outputs = []
    for staged_name in ("g1.faa", "zz9.faa"):
        run_dir = tmp_path / staged_name.replace(".", "_")
        run_dir.mkdir()
        staged = _stage(run_dir, staged_name)
        manifest = run_dir / "ids.tsv"
        manifest.write_text(f"GCA_900110615\t{staged_name}\n")
        out = run_dir / "protein_table.tsv"
        subprocess.run(
            [sys.executable, str(REPO / "bin" / "builders" / "build_protein_table.py"),
             "--faa-dir", str(staged), "--id-manifest", str(manifest), "-o", str(out)],
            check=True,
        )
        outputs.append(out.read_bytes())
    assert outputs[0] == outputs[1]


# --- B2 integration: sequence + hash reach the canonical table --------------

def test_protein_table_carries_sequence_and_hash(tmp_path):
    import hashlib
    out = tmp_path / "protein_table.tsv"
    subprocess.run(
        [sys.executable, str(REPO / "bin" / "builders" / "build_protein_table.py"),
         "--faa-dir", str(FIXTURES / "prodigal"), "-o", str(out)],
        check=True,
    )
    df = pd.read_csv(out, sep="\t", dtype=str)
    assert {"sequence", "sequence_sha256"} <= set(df.columns)
    assert df.sequence.notna().all() and df.sequence_sha256.notna().all()
    for _, row in df.iterrows():
        # Recompute the way the downstream layer will.
        assert hashlib.sha256(row.sequence.encode()).hexdigest() == row.sequence_sha256
        assert int(row.sequence_length) == len(row.sequence)


# --- B5: the gate is explicit policy ---------------------------------------

def _thresholds():
    return yaml.safe_load((REPO / "assets" / "qc_thresholds.yml").read_text())


def test_default_policy_excludes_low_quality():
    # The defect: a 0%-completeness genome classified low_quality and
    # passed, reaching annotation and comparative genomics under hard_gate.
    th = _thresholds()
    bands = build_qc_table.gate_pass_bands(th)
    assert "low_quality" not in bands
    assert build_qc_table.classify_mimag(0.0, 0.0, False, 0, th) == "low_quality"
    assert build_qc_table.classify_mimag(0.0, 0.0, False, 0, th) not in bands


def test_low_quality_can_be_retained_explicitly():
    # Retaining low-quality genomes stays possible — but as a deliberate
    # config choice, not an accident of the code.
    th = _thresholds()
    th["gate"]["pass_bands"] = ["high_quality", "medium_quality", "low_quality"]
    assert "low_quality" in build_qc_table.gate_pass_bands(th)


def test_unknown_band_name_is_rejected():
    # A typo would otherwise silently exclude every genome.
    with pytest.raises(ValueError, match="unknown band"):
        build_qc_table.gate_pass_bands({"gate": {"pass_bands": ["medium-quality"]}})


def test_absent_gate_section_falls_back_to_documented_default():
    assert build_qc_table.gate_pass_bands({}) == {"high_quality", "medium_quality"}


@pytest.mark.parametrize(
    "completeness,contamination,rrna,trna,expected",
    [
        (98.5, 0.8, True, 25, "high_quality"),
        (98.5, 0.8, True, None, "medium_quality"),   # tRNA evidence absent
        (98.5, 0.8, None, 25, "medium_quality"),     # rRNA evidence absent
        (76.2, 3.1, True, 20, "medium_quality"),
        (12.0, 2.0, False, 1, "low_quality"),
        (95.0, 30.0, True, 25, "fail"),
    ],
)
def test_mimag_bands_across_the_required_cases(
    completeness, contamination, rrna, trna, expected
):
    # The five cases the brief requires regression cover for: high quality,
    # low completeness, high contamination, missing tRNA, missing rRNA.
    th = _thresholds()
    assert build_qc_table.classify_mimag(
        completeness, contamination, rrna,
        pd.NA if trna is None else trna, th,
    ) == expected


# --- the dispatcher Nextflow actually calls --------------------------------

def test_dispatcher_runs_a_builder_with_only_bin_on_path(tmp_path):
    """Nextflow adds bin/ to a task's PATH but NOT bin/builders/, so the
    module invokes builders through bin/archeaflow_build.py. If that stops
    working, CANONICAL_TABLES fails with 'command not found' at run time —
    which no Python test would otherwise catch.
    """
    import os
    env = dict(os.environ)
    env["PATH"] = f"{REPO / 'bin'}{os.pathsep}{env['PATH']}"
    env.pop("PYTHONPATH", None)   # prove it works without help

    out = tmp_path / "protein_table.tsv"
    result = subprocess.run(
        ["archeaflow_build.py", "protein_table",
         "--faa-dir", str(FIXTURES / "prodigal"), "-o", str(out)],
        env=env, capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stderr
    df = pd.read_csv(out, sep="\t", dtype=str)
    assert {"sequence", "sequence_sha256"} <= set(df.columns)
    assert len(df) > 0


def test_dispatcher_rejects_an_unknown_builder(tmp_path):
    import os
    env = dict(os.environ)
    env["PATH"] = f"{REPO / 'bin'}{os.pathsep}{env['PATH']}"
    result = subprocess.run(
        ["archeaflow_build.py", "not_a_builder"],
        env=env, capture_output=True, text=True,
    )
    assert result.returncode != 0
    assert "no such builder" in result.stderr


def test_every_builder_is_reachable_through_the_dispatcher():
    # Guards against a builder being added to bin/builders/ and silently
    # not being wired into the canonical stage.
    import runpy

    sys.path.insert(0, str(REPO / "bin"))

    mod = runpy.run_path(
        str(REPO / "bin" / "archeaflow_build.py")
    )

    reachable = set(mod["available"]())

    on_disk = {
        p.stem.replace("build_", "", 1)
        for p in (REPO / "bin" / "builders").glob("build_*.py")
    }

    # Core invariant: dispatcher and filesystem must agree exactly.
    assert reachable == on_disk

    # Important canonical builders that must remain dispatcher-reachable.
    required = {
        "candidate_manifest",
        "cgc_annotation_matrix",
        "cgc_summary_matrix",
        "sulfatase_matrix",
        "sulfatase_table",
        "mag_table",
    }

    assert required <= reachable