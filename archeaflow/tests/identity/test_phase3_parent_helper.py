"""Phase 3 parent-owned assembly/binning identity boundary tests.

These use the installed 1.1.0 wheel and synthetic FASTA/version evidence; no
biological pipeline, database, container, or network access is involved.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "bin" / "identity"))

import archeaflow_identity as af  # noqa: E402
import phase3_identity as p3  # noqa: E402


SUBMISSION_ID = "bdaff49d-0e5e-49f7-b71d-c58a58ba76ab"
REQUEST_DIGEST = af.H(["phase3-test-request"])
SAMPLE_ID = af.H(["phase3-test-sample"])
FASTA = b">contigB\nACGT\n>contigA\nTTTTGGGG\n"


def _subprocess_env() -> dict[str, str]:
    """Expose the checked-in identity package to child interpreters.

    pytest.ini puts ``identity/src`` on the parent process path, but direct
    subprocesses do not inherit pytest's ``pythonpath`` setting. Adding it here
    keeps CLI tests working under both the pinned parent runtime and a plain
    ``python3 -m pytest`` invocation without changing identity behavior.
    """
    env = dict(os.environ)
    identity_src = str(ROOT / "identity" / "src")
    existing = env.get("PYTHONPATH")
    env["PYTHONPATH"] = (
        identity_src
        if not existing
        else f"{identity_src}{os.pathsep}{existing}"
    )
    return env


def _params(**overrides: object) -> dict[str, object]:
    value: dict[str, object] = {
        "assembler": "megahit",
        "binning_tools": ["maxbin2", "metabat2"],
        "binning_map_mode": "group",
        "coassemble_group": True,
        "ancient_dna": False,
        "host_fasta": None,
        "min_contig_size": 1500,
        "refine_bins": False,
        "run_qc": True,
        "run_checkm2": False,
        "gtdb_db": None,
        "skip_steps": [],
    }
    value.update(overrides)
    return value


def _evidence(**overrides: object) -> dict[str, object]:
    value: dict[str, object] = {
        "pipeline": "nf-core/mag",
        "pipeline_version": "5.5.0",
        "assembler": "MEGAHIT",
        "assembler_version": "1.2.9",
        "binner_versions": [["MetaBAT2", "2.15.0"], ["MaxBin2", "2.2.7"]],
        "version_sources": {
            "assembler:megahit": "pipeline_info/nf_core_mag_software_mqc_versions.yml",
            "binner:metabat2": "pipeline_info/nf_core_mag_software_mqc_versions.yml",
            "binner:maxbin2": "pipeline_info/nf_core_mag_software_mqc_versions.yml",
        },
    }
    value.update(overrides)
    return value


def _envelope(params: dict[str, object]) -> dict[str, object]:
    return {
        "identity_envelope_version": "identity_envelope_v1",
        "submission_id": SUBMISSION_ID,
        "params_digest": af.params_digest(params),
        "samples": [{"sample_id": SAMPLE_ID, "request_digest": REQUEST_DIGEST}],
    }


def _metadata(
    fasta_path: Path,
    *,
    params: dict[str, object] | None = None,
    evidence: dict[str, object] | None = None,
    **overrides: object,
) -> dict[str, object]:
    value: dict[str, object] = {
        "parameters": params if params is not None else _params(),
        "execution_evidence": evidence if evidence is not None else _evidence(),
        "assembly_status": "SUCCESS",
        "binning_status": "SUCCESS",
        "recovered_bin_count": 2,
        "assembly_fasta": str(fasta_path),
        "completed_at": "2026-11-25T00:00:00+00:00",
    }
    value.update(overrides)
    return value


def _call_finalize(
    root: Path,
    output: Path,
    fasta_path: Path,
    *,
    params: dict[str, object] | None = None,
    evidence: dict[str, object] | None = None,
    **overrides: object,
) -> dict[str, object]:
    effective_params = params if params is not None else _params()
    return p3.finalize_phase3(
        root=root,
        envelope=_envelope(effective_params),
        summary={"submission_id": SUBMISSION_ID},
        metadata=_metadata(
            fasta_path, params=effective_params, evidence=evidence, **overrides
        ),
        output_dir=output,
    )


class TestPhase3ParameterClassification(unittest.TestCase):
    def test_stage_digests_are_isolated(self):
        base = _params()
        qc_only = _params(run_qc=False, gtdb_db="/db/gtdb")
        taxonomy_only = _params(skip_steps=["gtdbtk"])
        binning_only = _params(min_contig_size=2000)

        self.assertEqual(
            p3.assembly_params_digest(base), p3.assembly_params_digest(qc_only)
        )
        self.assertEqual(
            p3.assembly_params_digest(base), p3.assembly_params_digest(binning_only)
        )
        self.assertEqual(
            p3.binning_params_digest(base), p3.binning_params_digest(qc_only)
        )
        self.assertEqual(
            p3.binning_params_digest(base), p3.binning_params_digest(taxonomy_only)
        )
        self.assertNotEqual(
            p3.qc_params_digest(base), p3.qc_params_digest(qc_only)
        )
        self.assertNotEqual(
            p3.taxonomy_params_digest(base), p3.taxonomy_params_digest(taxonomy_only)
        )
        self.assertNotEqual(
            p3.binning_params_digest(base), p3.binning_params_digest(binning_only)
        )
        self.assertNotEqual(
            p3.qc_params_digest(base), p3.qc_params_digest(binning_only)
        )

    def test_min_contig_size_is_binning_and_qc_not_assembly(self):
        self.assertIn("min_contig_size", p3.STAGE_PARAMETERS["binning"])
        self.assertIn("min_contig_size", p3.STAGE_PARAMETERS["qc"])
        self.assertNotIn("min_contig_size", p3.STAGE_PARAMETERS["assembly"])

    def test_skip_steps_expand_to_explicit_stage_parameters(self):
        normalized = p3.normalize_resolved_parameters(_params(skip_steps=["clipping", "prodigal"]))
        self.assertTrue(normalized["skip_clipping"])
        self.assertTrue(normalized["skip_prodigal"])
        self.assertNotIn("skip_steps", normalized)

    def test_unknown_parameter_fails_closed(self):
        with self.assertRaises(p3.Phase3IdentityError):
            p3.normalize_resolved_parameters(_params(mystery_flag=True))

    def test_additional_args_require_explicit_stage_assignment(self):
        params = _params(additional_args={"--kmer-size": 31})
        with self.assertRaises(p3.Phase3IdentityError):
            p3.normalize_resolved_parameters(params)
        normalized = p3.normalize_resolved_parameters(
            params, {"kmer_size": ["assembly"]}
        )
        self.assertEqual(
            normalized["additional_args_by_stage"]["assembly"], {"kmer_size": 31}
        )
        self.assertEqual(normalized["additional_args_by_stage"]["binning"], {})
        qc = p3.qc_params_digest(params, {"kmer_size": ["assembly"]})
        self.assertEqual(qc, p3.qc_params_digest(_params()))

    def test_controlled_additional_args_are_rejected(self):
        for key in ("--assembler", "--skip_binning", "--min_contig_size"):
            with self.subTest(key=key), self.assertRaises(p3.Phase3IdentityError):
                p3.normalize_resolved_parameters(
                    _params(additional_args={key: "override"}),
                    {key.lstrip("-").replace("-", "_"): ["assembly"]},
                )

    def test_binner_versions_are_sorted_pairs(self):
        pairs = p3.normalize_binner_versions(
            [["MetaBAT2", "2.15.0"], ["ComeBin", "1.0.0"]]
        )
        self.assertEqual(pairs, [["comebin", "1.0.0"], ["metabat2", "2.15.0"]])


class TestPhase3Digests(unittest.TestCase):
    def test_formulas_are_exact(self):
        params = _params()
        a_params = p3.assembly_params_digest(params)
        b_params = p3.binning_params_digest(params)
        content = af.H_bytes(af.normalize_fasta(FASTA))
        a_config = p3.assembly_config_digest("nf-core/mag", "5.5.0", a_params)
        b_config = p3.binning_config_digest(
            "nf-core/mag", "5.5.0", b_params, p3.normalize_binner_versions(_evidence()["binner_versions"])
        )
        a_id = p3.assembly_id(SAMPLE_ID, a_config, content)
        context = p3.binning_context_id(a_id, b_config)
        self.assertEqual(
            a_config,
            af.H(
                [
                    "assembly_config_v1",
                    {
                        "pipeline": "nf-core/mag",
                        "pipeline_version": "5.5.0",
                        "assembly_params_digest": a_params,
                        "normalization": "AF-FASTA-1",
                    },
                ]
            ),
        )
        self.assertEqual(
            a_id,
            af.H(["assembly_v1", "AF-FASTA-1", SAMPLE_ID, a_config, content]),
        )
        self.assertEqual(
            p3.assembly_attempt_id(SUBMISSION_ID, REQUEST_DIGEST, 1, SAMPLE_ID, a_config),
            af.H(
                [
                    "assembly_attempt_v1",
                    SUBMISSION_ID,
                    REQUEST_DIGEST,
                    1,
                    SAMPLE_ID,
                    a_config,
                ]
            ),
        )
        self.assertEqual(
            p3.binning_attempt_id(SUBMISSION_ID, REQUEST_DIGEST, 1, context),
            af.H(["binning_attempt_v1", SUBMISSION_ID, REQUEST_DIGEST, 1, context]),
        )


class TestPhase3Persistence(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        self.root = self.base / "identity-root"
        self.root.mkdir()
        self.output = self.base / "canonical"
        self.fasta = self.base / "assembly.fa"
        self.fasta.write_bytes(FASTA)

    def tearDown(self):
        self.temp.cleanup()

    def test_root_preflight_and_attempt_counter(self):
        p3.require_identity_root(self.root)
        first = p3.allocate_attempt_index(self.root, "assembly", af.H(["allocation"]))
        second = p3.allocate_attempt_index(self.root, "assembly", af.H(["allocation"]))
        other = p3.allocate_attempt_index(self.root, "assembly", af.H(["other"]))
        self.assertEqual((first, second, other), (1, 2, 1))
        with self.assertRaises(p3.Phase3IdentityError):
            p3.require_identity_root(self.base / "missing")

    def test_sequence_object_reuse_and_collision_failure(self):
        first = p3.publish_sequence_object(self.root, FASTA)
        second = p3.publish_sequence_object(self.root, FASTA)
        self.assertFalse(first["reused"])
        self.assertTrue(second["reused"])
        self.assertEqual(first["content_digest"], second["content_digest"])
        path = self.root / first["object_path"]
        self.assertEqual(path.read_bytes(), af.normalize_fasta(FASTA))
        path.write_bytes(b">contigA\nCCCC\n")
        with self.assertRaises(p3.Phase3IdentityError):
            p3.publish_sequence_object(self.root, FASTA)

    def test_immutable_tsv_row_conflict_is_rejected(self):
        row = p3._empty_row(
            p3.ASSEMBLY_ATTEMPT_SCHEMA,
            assembly_attempt_id=SUBMISSION_ID,
            submission_id=SUBMISSION_ID,
            sample_id=SAMPLE_ID,
            request_digest=REQUEST_DIGEST,
            attempt_index=1,
            assembly_config_digest=af.H(["config"]),
            assembly_allocation_key=af.H(["key"]),
            status="SUCCESS",
            assembly_generated="true",
            assembly_id=af.H(["assembly"]),
            params_digest=af.H(["params"]),
            assembly_params_digest=af.H(["a-params"]),
            identity_impl_version=p3.IDENTITY_IMPL_VERSION,
            created_at="2026-11-25T00:00:00+00:00",
            completed_at="2026-11-25T00:00:00+00:00",
        )
        result = p3.upsert_tsv_rows(
            self.output / "assembly_attempt.tsv", p3.ASSEMBLY_ATTEMPT_SCHEMA, [row]
        )
        self.assertEqual(result["added"], 1)
        repeated = p3.upsert_tsv_rows(
            self.output / "assembly_attempt.tsv", p3.ASSEMBLY_ATTEMPT_SCHEMA, [row]
        )
        self.assertEqual(repeated["reused"], 1)
        changed = dict(row)
        changed["status"] = "FAILED"
        with self.assertRaises(p3.Phase3IdentityError):
            p3.upsert_tsv_rows(
                self.output / "assembly_attempt.tsv", p3.ASSEMBLY_ATTEMPT_SCHEMA, [changed]
            )


class TestPhase3PathIsolation(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        self.root = self.base / "identity-root"
        self.work = self.base / "work"
        self.outdir = self.base / "results"
        for path in (self.root, self.work, self.outdir):
            path.mkdir()

    def tearDown(self):
        self.temp.cleanup()

    def _assert_overlap(self, root, work, outdir, expected_phrase):
        with self.assertRaises(p3.Phase3IdentityError) as raised:
            p3.require_isolated_identity_root(
                root, work, outdir, base_dir=self.base
            )
        message = str(raised.exception)
        self.assertIn(expected_phrase, message)
        self.assertIn(str(p3.canonicalize_path(root, "root", self.base)), message)
        self.assertIn("must be outside both", message)

    def test_identical_work_or_output_directory_is_rejected(self):
        with self.subTest(label="work_dir"):
            self._assert_overlap(
                self.root, self.root, self.outdir, "same directory as"
            )
        with self.subTest(label="outdir"):
            self._assert_overlap(
                self.root, self.work, self.root, "same directory as"
            )

    def test_root_inside_work_or_output_directory_is_rejected(self):
        work_root = self.work / "identity-root"
        output_root = self.outdir / "identity-root"
        work_root.mkdir()
        output_root.mkdir()
        with self.subTest(label="work_dir"):
            self._assert_overlap(
                work_root, self.work, self.outdir, "inside Nextflow work directory"
            )
        with self.subTest(label="outdir"):
            self._assert_overlap(
                output_root, self.work, self.outdir, "inside resolved pipeline output directory"
            )

    def test_work_or_output_directory_inside_root_is_rejected(self):
        scope = self.base / "scope"
        work_in_scope = scope / "work"
        output_in_scope = scope / "results"
        for path in (scope, work_in_scope, output_in_scope):
            path.mkdir()
        with self.subTest(label="work_dir"):
            self._assert_overlap(
                scope, work_in_scope, self.outdir, "inside identity root"
            )
        with self.subTest(label="outdir"):
            self._assert_overlap(
                scope, self.work, output_in_scope, "inside identity root"
            )
        with self.subTest(label="outdir_descendant"):
            self._assert_overlap(
                scope, self.work, output_in_scope / "nested", "inside identity root"
            )

    def test_dot_dot_and_relative_paths_use_the_runtime_base(self):
        resolved = p3.require_isolated_identity_root(
            "identity-root", "./work/../work", "results/.", base_dir=self.base
        )
        self.assertEqual(resolved, self.root.resolve())

        root_in_work = self.work / "identity-root"
        root_in_work.mkdir()
        self._assert_overlap(
            root_in_work,
            self.base / "work" / "missing" / "..",
            self.outdir,
            "inside Nextflow work directory",
        )

    def test_symlink_alias_is_treated_as_the_same_directory(self):
        work_alias = self.base / "work-alias"
        work_alias.symlink_to(self.root, target_is_directory=True)
        self._assert_overlap(self.root, work_alias, self.outdir, "same directory as")

    def test_missing_output_through_symlinked_ancestor_is_resolved(self):
        real_parent = self.base / "real-parent"
        real_parent.mkdir()
        alias_parent = self.base / "alias-parent"
        alias_parent.symlink_to(real_parent, target_is_directory=True)
        missing_outdir = alias_parent / "not-yet-created" / "results"
        self.assertFalse(missing_outdir.exists())
        self._assert_overlap(
            real_parent, self.work, missing_outdir, "inside identity root"
        )

    def test_separate_root_keeps_existing_lock_check(self):
        resolved = p3.require_isolated_identity_root(
            self.root, self.work, self.outdir, base_dir=self.base
        )
        self.assertEqual(resolved, self.root.resolve())
        self.assertTrue((self.root / ".phase3-lock-probe").exists() is False)


class TestPhase3Lifecycle(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        self.root = self.base / "identity-root"
        self.root.mkdir()
        self.output = self.base / "canonical"
        self.fasta = self.base / "assembly.fa"
        self.fasta.write_bytes(FASTA)

    def tearDown(self):
        self.temp.cleanup()

    def test_success_retry_and_multiple_binning_contexts(self):
        first = _call_finalize(self.root, self.output, self.fasta)
        second = _call_finalize(self.root, self.output, self.fasta)
        changed_params = _params(binning_tools=["metabat2"])
        changed_evidence = _evidence(
            binner_versions=[["MetaBAT2", "2.15.0"]],
            version_sources={
                "assembler:megahit": "pipeline_info/nf_core_mag_software_mqc_versions.yml",
                "binner:metabat2": "pipeline_info/nf_core_mag_software_mqc_versions.yml",
            },
        )
        third = _call_finalize(
            self.root,
            self.output,
            self.fasta,
            params=changed_params,
            evidence=changed_evidence,
        )

        self.assertEqual(first["assembly_attempt"]["attempt_index"], 1)
        self.assertEqual(second["assembly_attempt"]["attempt_index"], 2)
        self.assertEqual(third["assembly_attempt"]["attempt_index"], 3)
        self.assertNotEqual(
            first["assembly_attempt"]["assembly_attempt_id"],
            second["assembly_attempt"]["assembly_attempt_id"],
        )
        self.assertEqual(first["assembly_attempt"]["assembly_id"], third["assembly_attempt"]["assembly_id"])
        self.assertNotEqual(
            first["binning"]["binning_context_id"], third["binning"]["binning_context_id"]
        )
        self.assertFalse(first["sequence_object"]["reused"])
        self.assertTrue(third["sequence_object"]["reused"])

        attempts = p3.read_tsv_rows(
            self.output / "assembly_attempt.tsv", p3.ASSEMBLY_ATTEMPT_SCHEMA
        )
        contexts = p3.read_tsv_rows(
            self.output / "binning_context.tsv", p3.BINNING_CONTEXT_SCHEMA
        )
        binning = p3.read_tsv_rows(
            self.output / "binning_attempt.tsv", p3.BINNING_ATTEMPT_SCHEMA
        )
        assemblies = p3.read_tsv_rows(
            self.output / "assembly_table.tsv", p3.ASSEMBLY_TABLE_SCHEMA
        )
        self.assertEqual(len(attempts), 3)
        self.assertEqual(len(contexts), 2)
        self.assertEqual(len(binning), 3)
        self.assertEqual(len(assemblies), 1)
        self.assertTrue(all(row["status"] == "SUCCESS" for row in attempts))
        self.assertTrue(all(row["assembly_generated"] == "true" for row in attempts))

    def test_failed_assembly_has_no_artifact_or_binning_attempt(self):
        failed_evidence = _evidence(binner_versions=[], version_sources={"assembler:megahit": "child.log"})
        payload = _call_finalize(
            self.root,
            self.output,
            self.fasta,
            evidence=failed_evidence,
            assembly_status="FAILED",
            binning_status="SKIPPED",
            failure_code="ASSEMBLER_FAILED",
            failure_message="child returned 1",
            skip_reason="assembly did not succeed",
            assembly_fasta=None,
        )
        self.assertIsNone(payload["sequence_object"])
        self.assertIsNone(payload["assembly_attempt"]["assembly_id"])
        self.assertFalse((self.output / "assembly_table.tsv").exists())
        self.assertFalse((self.output / "binning_attempt.tsv").exists())
        attempts = p3.read_tsv_rows(
            self.output / "assembly_attempt.tsv", p3.ASSEMBLY_ATTEMPT_SCHEMA
        )
        self.assertEqual(attempts[0]["status"], "FAILED")
        self.assertEqual(attempts[0]["failure_code"], "ASSEMBLER_FAILED")

    def test_zero_bins_and_skipped_binning_are_recorded(self):
        zero = _call_finalize(
            self.root,
            self.output,
            self.fasta,
            binning_status="ZERO_BINS",
            recovered_bin_count=0,
        )
        self.assertEqual(zero["binning"]["status"], "ZERO_BINS")
        rows = p3.read_tsv_rows(
            self.output / "binning_attempt.tsv", p3.BINNING_ATTEMPT_SCHEMA
        )
        self.assertEqual(rows[0]["recovered_bin_count"], "0")
        skipped_evidence = _evidence(
            binner_versions=[],
            version_sources={"assembler:megahit": "pipeline_info/nf_core_mag_software_mqc_versions.yml"},
        )
        skipped = _call_finalize(
            self.root,
            self.output,
            self.fasta,
            evidence=skipped_evidence,
            binning_status="SKIPPED",
            recovered_bin_count=None,
            skip_reason="bins disabled by request",
        )
        self.assertEqual(skipped["binning"]["status"], "SKIPPED")
        rows = p3.read_tsv_rows(
            self.output / "binning_attempt.tsv", p3.BINNING_ATTEMPT_SCHEMA
        )
        skipped_row = next(row for row in rows if row["binning_status"] == "SKIPPED")
        self.assertEqual(skipped_row["recovered_bin_count"], "")
        self.assertEqual(skipped_row["skip_reason"], "bins disabled by request")

    def test_precomputed_assembly_requires_verifiable_evidence(self):
        missing = _evidence(precomputed_assembly=True)
        missing.pop("precomputed_assembly_evidence", None)
        with self.assertRaises(p3.Phase3IdentityError):
            _call_finalize(
                self.root, self.output, self.fasta, evidence=missing
            )
        complete = _evidence(
            precomputed_assembly=True,
            precomputed_assembly_evidence={
                "assembler": "SPAdes",
                "assembler_version": "3.15.5",
                "source": "request.evidence.assembler_version",
            },
            assembler="spades",
            assembler_version="3.15.5",
            version_sources={"assembler:spades": "request.evidence.assembler_version",
                             "binner:metabat2": "pipeline_info/nf_core_mag_software_mqc_versions.yml",
                             "binner:maxbin2": "pipeline_info/nf_core_mag_software_mqc_versions.yml"},
        )
        payload = _call_finalize(
            self.root,
            self.output,
            self.fasta,
            params=_params(assembler="spades"),
            evidence=complete,
        )
        self.assertFalse(payload["assembly_attempt"]["assembly_generated"])

    def test_multi_sample_coenassembly_is_rejected(self):
        envelope = _envelope(_params())
        envelope["samples"] = [
            {"sample_id": SAMPLE_ID, "request_digest": REQUEST_DIGEST},
            {"sample_id": af.H(["other"]), "request_digest": af.H(["other-request"])},
        ]
        with self.assertRaises(p3.Phase3IdentityError):
            p3.finalize_phase3(
                root=self.root,
                envelope=envelope,
                summary={"submission_id": SUBMISSION_ID},
                metadata=_metadata(self.fasta),
                output_dir=self.output,
            )

    def test_lineage_validation_rejects_failed_parent_attempt(self):
        tables = {
            p3.ASSEMBLY_ATTEMPT_SCHEMA.filename: [
                {
                    "assembly_attempt_id": af.H(["a"]),
                    "submission_id": SUBMISSION_ID,
                    "sample_id": SAMPLE_ID,
                    "request_digest": REQUEST_DIGEST,
                    "attempt_index": "1",
                    "assembly_config_digest": af.H(["config"]),
                    "assembly_allocation_key": af.H(["key"]),
                    "status": "FAILED",
                    "assembly_generated": "true",
                    "assembly_id": "",
                    "params_digest": af.H(["params"]),
                    "assembly_params_digest": af.H(["a-params"]),
                    "failure_code": "F",
                    "failure_message": "failed",
                    "skip_reason": "",
                    "identity_impl_version": p3.IDENTITY_IMPL_VERSION,
                    "created_at": "t",
                    "completed_at": "t",
                }
            ]
        }
        with self.assertRaises(p3.Phase3IdentityError):
            p3.validate_phase3_tables(self.root, tables)


class TestPhase3ParentCli(unittest.TestCase):
    HELPER = ROOT / "bin" / "identity" / "identity_parent.py"

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        self.root = self.base / "identity-root"
        self.root.mkdir()
        self.fasta = self.base / "assembly.fa"
        self.fasta.write_bytes(FASTA)

    def tearDown(self):
        self.temp.cleanup()

    def _run_raw(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(self.HELPER), *args],
            capture_output=True,
            text=True,
            env=_subprocess_env(),
        )

    def _run(self, *args: str) -> dict[str, object]:
        completed = self._run_raw(*args)
        self.assertEqual(
            completed.returncode,
            0,
            msg=f"stdout={completed.stdout}\nstderr={completed.stderr}",
        )
        return json.loads(completed.stdout)

    def _classification_inputs(self) -> tuple[Path, Path]:
        samplesheet = self.base / "samplesheet.csv"
        samplesheet.write_text(
            "sample_id,project_id,project_sample_key\n"
            "S1,project-A,sample-1\n",
            encoding="utf-8",
        )
        config = self.base / "identity_config.json"
        config.write_text('{"biosample_policy": null}\n', encoding="utf-8")
        return samplesheet, config

    def test_preflight_cli_reports_existing_isolated_lockable_root(self):
        output = self.base / "preflight.json"
        work = self.base / "work"
        outdir = self.base / "results"
        work.mkdir()
        outdir.mkdir()
        samplesheet, config = self._classification_inputs()
        payload = self._run(
            "phase3-preflight",
            "--root", str(self.root),
            "--base-dir", str(self.base),
            "--work-dir", str(work),
            "--outdir", str(outdir),
            "--output", str(output),
            "--samplesheet", str(samplesheet),
            "--config", str(config),
        )
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["identity_root"], str(self.root.resolve()))
        self.assertEqual(payload["submission_mode"], "canonical")
        self.assertEqual(payload["sample_count"], 1)
        self.assertTrue(output.is_file())

    def test_preflight_cli_rejects_root_containing_work_directory(self):
        work = self.base / "work"
        work.mkdir()
        output = self.base / "preflight.json"
        samplesheet, config = self._classification_inputs()
        completed = self._run_raw(
            "phase3-preflight",
            "--root", str(self.base),
            "--base-dir", str(self.base),
            "--work-dir", str(work),
            "--outdir", str(self.base / "results"),
            "--output", str(output),
            "--samplesheet", str(samplesheet),
            "--config", str(config),
        )
        self.assertNotEqual(completed.returncode, 0)
        self.assertIn("inside identity root", completed.stderr)
        self.assertFalse(output.exists())

    def test_preflight_cli_reports_legacy_submission_mode(self):
        output = self.base / "legacy-preflight.json"
        work = self.base / "work"
        outdir = self.base / "results"
        work.mkdir()
        outdir.mkdir()
        samplesheet = self.base / "legacy-samplesheet.csv"
        samplesheet.write_text("sample_id\nOLD-1\n", encoding="utf-8")
        config = self.base / "legacy-identity-config.json"
        config.write_text('{"biosample_policy": null}\n', encoding="utf-8")
        payload = self._run(
            "phase3-preflight",
            "--root", str(self.root),
            "--base-dir", str(self.base),
            "--work-dir", str(work),
            "--outdir", str(outdir),
            "--output", str(output),
            "--samplesheet", str(samplesheet),
            "--config", str(config),
        )
        self.assertEqual(payload["submission_mode"], "legacy")
        self.assertEqual(payload["sample_count"], 1)

    def test_preflight_cli_rejects_mixed_before_root_isolation(self):
        output = self.base / "mixed-preflight.json"
        work = self.base / "work"
        work.mkdir()
        samplesheet = self.base / "mixed-samplesheet.csv"
        samplesheet.write_text(
            "sample_id,project_id,project_sample_key\n"
            "S1,project-A,sample-1\n"
            "OLD-1\n",
            encoding="utf-8",
        )
        config = self.base / "mixed-identity-config.json"
        config.write_text('{"biosample_policy": null}\n', encoding="utf-8")
        completed = self._run_raw(
            "phase3-preflight",
            "--root", str(self.root),
            "--base-dir", str(self.base),
            "--work-dir", str(work),
            "--outdir", str(self.base / "results"),
            "--output", str(output),
            "--samplesheet", str(samplesheet),
            "--config", str(config),
        )
        self.assertNotEqual(completed.returncode, 0)
        self.assertIn("consistently canonical or legacy-only", completed.stderr)
        self.assertNotIn("inside identity root", completed.stderr)
        self.assertFalse(output.exists())
        self.assertFalse((self.root / "v1").exists())

    def test_finalize_cli_flattens_namespaced_adapter_metadata(self):
        params = _params()
        envelope_path = self.base / "envelope.json"
        summary_path = self.base / "summary.json"
        metadata_path = self.base / "metadata.json"
        output_path = self.base / "final.json"
        artifacts = self.base / "artifacts"
        envelope_path.write_text(json.dumps(_envelope(params)), encoding="utf-8")
        summary_path.write_text(json.dumps({"submission_id": SUBMISSION_ID}), encoding="utf-8")
        # Simulate the adapter contract exactly: native identity metadata stays
        # top-level while Phase 3 evidence is additive and namespaced.
        metadata_path.write_text(
            json.dumps(
                {
                    "adapter": "mag",
                    "binning_status": "REQUIRED",
                    "phase3": _metadata(self.fasta, params=params),
                }
            ),
            encoding="utf-8",
        )
        payload = self._run(
            "finalize-phase3",
            "--root", str(self.root),
            "--envelope", str(envelope_path),
            "--summary-input", str(summary_path),
            "--metadata", str(metadata_path),
            "--output-dir", str(artifacts),
            "--output", str(output_path),
        )
        self.assertTrue(payload["validated"])
        self.assertEqual(payload["submission_id"], SUBMISSION_ID)
        self.assertEqual(payload["assembly_attempt"]["status"], "SUCCESS")
        self.assertTrue((artifacts / "assembly_attempt.tsv").is_file())

    def test_additional_args_stages_inline_and_file_are_equivalent(self):
        assignments = {"kmer_size": ["assembly"]}
        assignment_file = self.base / "stages.json"
        assignment_file.write_text(json.dumps(assignments), encoding="utf-8")
        params = _params(additional_args={"--kmer-size": 31})
        envelope_path = self.base / "envelope.json"
        summary_path = self.base / "summary.json"
        metadata_path = self.base / "metadata.json"
        envelope_path.write_text(json.dumps(_envelope(params)), encoding="utf-8")
        summary_path.write_text(json.dumps({"submission_id": SUBMISSION_ID}), encoding="utf-8")
        metadata_path.write_text(
            json.dumps(_metadata(self.fasta, params=params)), encoding="utf-8"
        )
        digests = []
        for index, value in enumerate(
            (json.dumps(assignments), str(assignment_file)), start=1
        ):
            root = self.base / f"root-{index}"
            root.mkdir()
            payload = self._run(
                "finalize-phase3",
                "--root", str(root),
                "--envelope", str(envelope_path),
                "--summary-input", str(summary_path),
                "--metadata", str(metadata_path),
                "--output-dir", str(self.base / f"artifacts-{index}"),
                "--additional-args-stages", value,
                "--output", str(self.base / f"final-{index}.json"),
            )
            digests.append(payload["assembly_params_digest"])
        self.assertEqual(digests[0], digests[1])
        self.assertNotEqual(digests[0], p3.assembly_params_digest(_params()))


class TestPhase3FailureRetryAndConcurrency(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        self.root = self.base / "identity-root"
        self.root.mkdir()
        self.output = self.base / "canonical"
        self.fasta = self.base / "assembly.fa"
        self.fasta.write_bytes(FASTA)

    def tearDown(self):
        self.temp.cleanup()

    def _attempt_rows(self):
        return p3.read_tsv_rows(
            self.output / "assembly_attempt.tsv", p3.ASSEMBLY_ATTEMPT_SCHEMA
        )

    def _binning_rows(self):
        return p3.read_tsv_rows(
            self.output / "binning_attempt.tsv", p3.BINNING_ATTEMPT_SCHEMA
        )

    def test_executed_assembler_version_is_part_of_assembly_identity(self):
        params = _params()
        payload = _call_finalize(self.root, self.output, self.fasta, params=params)
        self.assertEqual(
            payload["assembly_params_digest"],
            p3.assembly_params_digest(dict(params, assembler_version="1.2.9")),
        )
        self.assertNotEqual(
            payload["assembly_params_digest"], p3.assembly_params_digest(params)
        )
        with self.assertRaises(p3.Phase3IdentityError):
            _call_finalize(
                self.root,
                self.base / "conflict",
                self.fasta,
                params=_params(assembler_version="9.9.9"),
            )

    def test_failed_assembly_is_persisted_then_retried_without_overwrite(self):
        failed = _call_finalize(
            self.root,
            self.output,
            self.fasta,
            evidence=_evidence(
                binner_versions=[],
                version_sources={"assembler:megahit": "child.log"},
            ),
            assembly_status="FAILED",
            binning_status="SKIPPED",
            failure_code="ASSEMBLER_FAILED",
            failure_message="child returned 1",
            skip_reason="assembly did not succeed",
            assembly_fasta=None,
        )
        retry = _call_finalize(self.root, self.output, self.fasta)

        rows = self._attempt_rows()
        self.assertEqual(len(rows), 2)
        self.assertEqual([row["attempt_index"] for row in rows], ["1", "2"])
        self.assertEqual(rows[0]["assembly_attempt_id"], failed["assembly_attempt"]["assembly_attempt_id"])
        self.assertEqual(rows[0]["status"], "FAILED")
        self.assertEqual(rows[0]["submission_id"], SUBMISSION_ID)
        self.assertEqual(rows[0]["sample_id"], SAMPLE_ID)
        self.assertEqual(rows[0]["request_digest"], REQUEST_DIGEST)
        self.assertEqual(rows[0]["assembly_id"], "")
        self.assertEqual(rows[1]["assembly_attempt_id"], retry["assembly_attempt"]["assembly_attempt_id"])
        self.assertEqual(rows[1]["status"], "SUCCESS")
        self.assertTrue(rows[1]["assembly_id"])

    def test_failed_binning_is_persisted_against_success_assembly_then_retried(self):
        first = _call_finalize(self.root, self.output, self.fasta)
        failed = _call_finalize(
            self.root,
            self.output,
            self.fasta,
            binning_status="FAILED",
            failure_code="BINNER_FAILED",
            failure_message="child returned 2",
            recovered_bin_count=None,
        )
        retry = _call_finalize(self.root, self.output, self.fasta)

        rows = sorted(
            self._binning_rows(), key=lambda row: int(row["attempt_index"])
        )
        self.assertEqual(len(rows), 3)
        self.assertEqual([row["attempt_index"] for row in rows], ["1", "2", "3"])
        self.assertEqual(
            [row["binning_status"] for row in rows], ["SUCCESS", "FAILED", "SUCCESS"]
        )
        failed_row = rows[1]
        self.assertEqual(
            failed_row["binning_attempt_id"], failed["binning"]["binning_attempt_id"]
        )
        self.assertEqual(failed_row["binning_context_id"], first["binning"]["binning_context_id"])
        self.assertEqual(
            failed_row["assembly_attempt_id"],
            failed["assembly_attempt"]["assembly_attempt_id"],
        )
        self.assertEqual(failed_row["recovered_bin_count"], "")
        self.assertEqual(failed_row["failure_code"], "BINNER_FAILED")
        persisted_by_id = {
            row["binning_attempt_id"]: row
            for row in p3.read_tsv_rows(
                self.output / "binning_attempt.tsv", p3.BINNING_ATTEMPT_SCHEMA
            )
        }
        self.assertEqual(
            persisted_by_id[first["binning"]["binning_attempt_id"]]["attempt_index"],
            "1",
        )

    def test_invalid_artifacts_on_failed_or_skipped_attempts_are_rejected(self):
        with self.assertRaises(p3.Phase3IdentityError):
            _call_finalize(
                self.root,
                self.base / "failed-with-artifact",
                self.fasta,
                assembly_status="FAILED",
                binning_status="SKIPPED",
                evidence=_evidence(
                    binner_versions=[],
                    version_sources={"assembler:megahit": "child.log"},
                ),
                failure_code="ASSEMBLER_FAILED",
                failure_message="child returned 1",
                skip_reason="assembly did not succeed",
                assembly_fasta=str(self.fasta),
            )
        with self.assertRaises(p3.Phase3IdentityError):
            _call_finalize(
                self.root,
                self.base / "skipped-with-artifact",
                self.fasta,
                assembly_status="SKIPPED",
                binning_status="SKIPPED",
                skip_reason="assembly disabled by request",
                assembly_fasta=str(self.fasta),
            )

        _call_finalize(self.root, self.output, self.fasta)
        tables = {
            name: p3.read_tsv_rows(self.output / name, p3.SCHEMA_BY_FILENAME[name])
            for name in p3.SCHEMA_BY_FILENAME
        }
        tables["binning_attempt.tsv"][0]["binning_status"] = "SKIPPED"
        tables["binning_attempt.tsv"][0]["recovered_bin_count"] = "2"
        with self.assertRaises(p3.Phase3IdentityError):
            p3.validate_phase3_tables(self.root, tables)

    def test_concurrent_allocations_are_distinct_and_monotonic(self):
        from concurrent.futures import ThreadPoolExecutor

        key = p3.assembly_allocation_key(
            SUBMISSION_ID, SAMPLE_ID, af.H(["concurrency-config"])
        )
        code = (
            "import sys; "
            f"sys.path.insert(0, {str(ROOT / 'bin' / 'identity')!r}); "
            "import phase3_identity as p3; "
            f"print(p3.allocate_attempt_index({str(self.root)!r}, 'assembly', {key!r}))"
        )

        def allocate(_: int) -> int:
            completed = subprocess.run(
                [sys.executable, "-c", code],
                capture_output=True,
                text=True,
                check=True,
                env=_subprocess_env(),
            )
            return int(completed.stdout.strip())

        with ThreadPoolExecutor(max_workers=8) as pool:
            indices = list(pool.map(allocate, range(8)))

        self.assertEqual(sorted(indices), list(range(1, 9)))
        counter = (
            self.root / "v1" / "attempts" / "assembly" / f"{key}.json"
        )
        self.assertEqual(json.loads(counter.read_text())["last_index"], 8)


if __name__ == "__main__":
    unittest.main()
