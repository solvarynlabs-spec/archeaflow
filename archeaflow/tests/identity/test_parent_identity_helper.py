"""Parent-side Phase 2 identity boundary tests.

These exercise the exact installed-wheel helper contract without launching
Nextflow, Docker, a database, or a biological pipeline.
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "bin" / "identity"))

import archeaflow_identity as af  # noqa: E402
import identity_parent as ip  # noqa: E402


def _write_samplesheet(path: Path, rows: list[dict[str, str]]) -> None:
    fields: list[str] = []
    for row in rows:
        for key in row:
            if key not in fields:
                fields.append(key)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def _write_config(path: Path) -> None:
    path.write_text(json.dumps({"biosample_policy": None}), encoding="utf-8")


def _request(
    sample_id: str, adapter: str, r1: str, r2: str, *, run_id: str | None = None
) -> dict[str, object]:
    payload = {
        "adapter": adapter,
        "pipeline": "nf-core/test",
        "pipeline_version": "1.0.0",
        "run_id": run_id or f"{adapter}-run",
        "parameters": {"threads": 1},
        "inputs": [
            {
                "sample_id": sample_id,
                "short_reads_1": r1,
                "short_reads_2": r2,
            }
        ],
    }
    return payload


def _digest_args(
    samplesheet: Path,
    request_path: Path,
    config: Path,
    output: Path,
    work_dir: Path,
) -> SimpleNamespace:
    return SimpleNamespace(
        samplesheet=str(samplesheet),
        request=str(request_path),
        config=str(config),
        work_dir=str(work_dir),
        adapter="",
        output=str(output),
    )


def _finalize_args(
    samplesheet: Path,
    config: Path,
    digests: list[Path],
    output_dir: Path,
    envelope_dir: Path,
    summary: Path,
    *,
    provenance: Path | None = None,
    resume: Path | None = None,
) -> SimpleNamespace:
    return SimpleNamespace(
        samplesheet=str(samplesheet),
        config=str(config),
        digests=[str(path) for path in digests],
        resume_envelope=str(resume) if resume else None,
        runtime_provenance=str(provenance) if provenance else None,
        output_dir=str(output_dir),
        envelope_dir=str(envelope_dir),
        summary=str(summary),
    )


class TestParentResolution(unittest.TestCase):
    def test_project_runscope_and_legacy_precedence(self):
        rows = [
            {"sample_id": "S1", "project_id": "P", "project_sample_key": "K"},
            {
                "sample_id": "S2",
                "sample_scope_token": "scope",
                "submitted_label": "  Label   One ",
            },
            {"sample_id": "S3", "legacy_sample_id": "S3"},
        ]
        canonical = af.resolve_submission_samples(ip._resolution_rows(rows[:2]), None)
        legacy = af.resolve_submission_samples(ip._resolution_rows(rows[2:]), None)
        self.assertEqual([item.mode for item in canonical], ["canonical", "canonical"])
        self.assertEqual(canonical[0].namespace, "project")
        self.assertEqual(canonical[1].namespace, "runscope")
        self.assertEqual(canonical[1].key, "Label One")
        self.assertEqual(legacy[0].mode, "legacy")
        self.assertEqual(legacy[0].sample_key, "S3")
        with self.assertRaises(af.MixedSubmissionError):
            af.resolve_submission_samples(ip._resolution_rows(rows), None)

    def test_partial_conflicting_and_label_only_inputs_fail_closed(self):
        for row in (
            {"sample_id": "S1", "submitted_label": "OnlyLabel"},
            {"sample_id": "S1", "project_id": "P"},
            {
                "sample_id": "S1",
                "biosample_accession": "SAMN1",
                "project_id": "P",
                "project_sample_key": "K",
            },
            {"sample_id": "S1", "project_id": "P", "legacy_sample_id": "OLD"},
        ):
            with self.subTest(row=row):
                with self.assertRaises(ip.ParentIdentityError):
                    ip._resolve_samplesheet([row], None)

    def test_mixed_canonical_and_legacy_samplesheet_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            samplesheet = Path(directory) / "samplesheet.csv"
            _write_samplesheet(
                samplesheet,
                [
                    {"sample_id": "S1", "project_id": "P", "project_sample_key": "K"},
                    {"sample_id": "OLD", "legacy_sample_id": "OLD"},
                ],
            )
            with self.assertRaises(ip.ParentIdentityError) as caught:
                ip._resolve_samplesheet(ip._read_samplesheet(samplesheet), None)
        self.assertIn("consistently canonical or legacy-only", str(caught.exception))


class TestParentDigests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.samplesheet = self.root / "samplesheet.csv"
        self.config = self.root / "identity_config.json"
        _write_samplesheet(
            self.samplesheet,
            [{"sample_id": "S1", "project_id": "P", "project_sample_key": "K"}],
        )
        _write_config(self.config)

    def tearDown(self):
        self.temp.cleanup()

    def _digest(self, root: Path, payload: dict[str, object], output: Path) -> dict:
        root.mkdir(parents=True, exist_ok=True)
        request_path = root / "request.json"
        request_path.write_text(json.dumps(payload), encoding="utf-8")
        return ip._digest_request(
            _digest_args(
                self.samplesheet, request_path, self.config, output, root
            )
        )

    def test_multi_genome_entries_group_by_source_sample_with_distinct_slots(self):
        work = self.root / "cohort"
        work.mkdir()
        (work / "bin1.fasta").write_bytes(b">bin1\nACGT\n")
        (work / "bin2.fasta").write_bytes(b">bin2\nTTTT\n")
        payload = {
            "adapter": "funcscan",
            "pipeline": "nf-core/funcscan",
            "pipeline_version": "4.0.0",
            "run_id": "funcscan-run",
            "parameters": {"run_amp_screening": True},
            "inputs": [
                {
                    "sample_id": "bin1",
                    "source_sample_id": "S1",
                    "fasta": "bin1.fasta",
                },
                {
                    "sample_id": "bin2",
                    "source_sample_id": "S1",
                    "fasta": "bin2.fasta",
                },
            ],
        }
        digest = self._digest(work, payload, self.root / "digest-cohort.json")
        self.assertEqual(len(digest["records"]), 1)
        record = digest["records"][0]
        self.assertEqual(record["source_sample_id"], "S1")
        self.assertEqual(record["request_sample_ids"], ["bin1", "bin2"])
        self.assertEqual(
            [row["request_sample_id"] for row in record["inputs"]], ["bin1", "bin2"]
        )
        self.assertEqual(len({row["slot_token"] for row in record["inputs"]}), 2)

    def test_digest_uses_exact_bytes_not_paths_or_session_metadata(self):
        first = self.root / "workA"
        second = self.root / "nested" / "workB"
        first.mkdir()
        second.mkdir(parents=True)
        pairs = (
            (first, "reads_R1.fq", "reads_R2.fq"),
            (second, "other_R1.fq.gz", "other_R2.fq.gz"),
        )
        for folder, r1_name, r2_name in pairs:
            (folder / r1_name).write_bytes(b"@read\nACGT\n+\n!!!!\n")
            (folder / r2_name).write_bytes(b"@read\nTTTT\n+\n####\n")

        payload_a = _request("S1", "mag", "reads_R1.fq", "reads_R2.fq", run_id="mag-a")
        payload_b = _request(
            "S1", "mag", "other_R1.fq.gz", "other_R2.fq.gz", run_id="mag-a"
        )
        digest_a = self._digest(first, payload_a, self.root / "digest-a.json")
        digest_b = self._digest(second, payload_b, self.root / "digest-b.json")

        record_a = digest_a["records"][0]
        record_b = digest_b["records"][0]
        self.assertEqual(record_a["request_digest"], record_b["request_digest"])
        self.assertEqual(record_a["sample_input_manifest"], record_b["sample_input_manifest"])
        self.assertEqual(
            [row["slot_token"] for row in record_a["inputs"]], ["default", "default"]
        )
        self.assertEqual(
            [row["role"] for row in record_a["inputs"]], ["R1", "R2"]
        )

        (second / "other_R1.fq.gz").write_bytes(b"@read\nAAAA\n+\n!!!!\n")
        digest_c = self._digest(
            second,
            _request("S1", "mag", "other_R1.fq.gz", "other_R2.fq.gz", run_id="mag-a"),
            self.root / "digest-c.json",
        )
        self.assertNotEqual(
            record_a["request_digest"], digest_c["records"][0]["request_digest"]
        )


class TestParentFinalization(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.samplesheet = self.root / "samplesheet.csv"
        self.config = self.root / "identity_config.json"
        self.provenance = self.root / "provenance.json"
        _write_samplesheet(
            self.samplesheet,
            [
                {"sample_id": "S1", "project_id": "P", "project_sample_key": "K1"},
                {"sample_id": "S2", "project_id": "P", "project_sample_key": "K2"},
            ],
        )
        _write_config(self.config)
        self.provenance.write_text(
            json.dumps(
                {
                    "distribution": "archeaflow_identity",
                    "package_version": af.VERSION,
                    "python_version": af.REFERENCE_PYTHON_VERSION,
                    "wheel_name": f"archeaflow_identity-{af.VERSION}-py3-none-any.whl",
                    "wheel_sha256": "a" * 64,
                }
            ),
            encoding="utf-8",
        )
        work = self.root / "work"
        work.mkdir()
        (work / "S1_R1.fastq").write_bytes(b"@r1\nAC\n+\n!!\n")
        (work / "S1_R2.fastq").write_bytes(b"@r2\nGT\n+\n##\n")
        (work / "S2_R1.fastq").write_bytes(b"@r1\nTG\n+\n!!\n")
        (work / "S2_R2.fastq").write_bytes(b"@r2\nCA\n+\n##\n")
        self.digests = []
        for adapter, sample_id in (("mag", "S1"), ("taxprofiler", "S2")):
            request_path = work / f"{adapter}.json"
            request_path.write_text(
                json.dumps(
                    _request(
                        sample_id,
                        adapter,
                        f"{sample_id}_R1.fastq",
                        f"{sample_id}_R2.fastq",
                    )
                ),
                encoding="utf-8",
            )
            output = work / f"digest-{adapter}.json"
            ip._digest_request(
                _digest_args(self.samplesheet, request_path, self.config, output, work)
            )
            self.digests.append(output)

    def tearDown(self):
        self.temp.cleanup()

    def _finalize(self, *, resume: Path | None = None) -> dict:
        output_dir = self.root / "artifacts"
        envelope_dir = self.root / "envelopes"
        summary = self.root / "summary.json"
        ip._finalize_submission(
            _finalize_args(
                self.samplesheet,
                self.config,
                self.digests,
                output_dir,
                envelope_dir,
                summary,
                provenance=self.provenance,
                resume=resume,
            )
        )
        return json.loads(summary.read_text(encoding="utf-8"))

    def test_artifacts_envelope_and_resume_contract(self):
        summary = self._finalize()
        self.assertTrue(af.is_submission_id(summary["submission_id"]))
        self.assertFalse(summary["resumed"])
        self.assertTrue(af.is_sha256_hex(summary["submission_request_fingerprint"]))

        expected_files = {
            "canonical_sample_identity.tsv",
            "sample_alias.tsv",
            "submission.tsv",
            "submission_sample.tsv",
            "sample_run_accession.tsv",
        }
        artifact_dir = self.root / "artifacts"
        self.assertEqual({path.name for path in artifact_dir.glob("*.tsv")}, expected_files)
        for name, digest in summary["canonical_artifact_digests"].items():
            self.assertEqual(af.H_bytes((artifact_dir / name).read_bytes()), digest)

        with (artifact_dir / "submission_sample.tsv").open(encoding="utf-8") as handle:
            submission_rows = list(csv.DictReader(handle, delimiter="\t"))
        resolved = ip._resolve_samplesheet(ip._read_samplesheet(self.samplesheet), None)
        expected_sample_ids = sorted(item.sample_key for item in resolved)
        self.assertEqual(
            sorted(row["sample_id"] for row in submission_rows), expected_sample_ids
        )
        self.assertEqual(
            sorted(row["sample_role"] for row in submission_rows),
            ["mag", "taxprofiler"],
        )

        envelopes = sorted((self.root / "envelopes").glob("envelope_*.json"))
        self.assertEqual(len(envelopes), 2)
        envelope = json.loads(envelopes[0].read_text(encoding="utf-8"))
        self.assertEqual(envelope["identity_envelope_version"], "identity_envelope_v1")
        self.assertEqual(envelope["submission_id"], summary["submission_id"])
        self.assertEqual(
            envelope["submission_request_fingerprint"],
            summary["submission_request_fingerprint"],
        )
        self.assertEqual(
            envelope["submission"]["submission_id"], summary["submission_id"]
        )
        self.assertEqual(
            envelope["runtime_provenance"]["provenance"]["wheel_sha256"], "a" * 64
        )
        self.assertEqual(envelope["runtime_provenance"]["preflight"]["status"], "ok")

        summary_path = self.root / "summary.json"
        resumed = self._finalize(resume=summary_path)
        self.assertTrue(resumed["resumed"])
        self.assertEqual(resumed["submission_id"], summary["submission_id"])

    def test_changed_request_fails_resume_instead_of_reusing_submission(self):
        summary = self._finalize()
        changed = list(self.digests)
        payload_path = self.root / "changed-digest.json"
        payload = json.loads(changed[0].read_text(encoding="utf-8"))
        payload["records"][0]["request_digest"] = af.H_bytes(b"changed")
        payload_path.write_text(json.dumps(payload), encoding="utf-8")
        args = _finalize_args(
            self.samplesheet,
            self.config,
            [payload_path, *changed[1:]],
            self.root / "artifacts2",
            self.root / "envelopes2",
            self.root / "summary2.json",
            resume=self.root / "summary.json",
        )
        with self.assertRaises(ip.ParentIdentityError) as caught:
            ip._finalize_submission(args)
        self.assertIn("Create a new submission", str(caught.exception))

    def test_one_sample_cannot_create_two_rows_within_one_submission(self):
        work = self.root / "work"
        digests = []
        for adapter, run_id in (("mag", "same-sample-mag"), ("taxprofiler", "same-sample-tax")):
            request_path = self.root / f"{adapter}-same.json"
            request_path.write_text(
                json.dumps(
                    _request(
                        "S1",
                        adapter,
                        "S1_R1.fastq",
                        "S1_R2.fastq",
                        run_id=run_id,
                    )
                ),
                encoding="utf-8",
            )
            output = self.root / f"digest-{adapter}-same.json"
            ip._digest_request(
                _digest_args(self.samplesheet, request_path, self.config, output, work)
            )
            digests.append(output)

        artifacts = self.root / "artifacts-same-sample"
        args = _finalize_args(
            self.samplesheet,
            self.config,
            digests,
            artifacts,
            self.root / "envelopes-same-sample",
            self.root / "summary-same-sample.json",
        )
        with self.assertRaises(ip.ParentIdentityError) as caught:
            ip._finalize_submission(args)
        self.assertIn("PRIMARY KEY (submission_id, sample_id)", str(caught.exception))
        self.assertIn("new submission", str(caught.exception))
        self.assertFalse((artifacts / "submission_sample.tsv").exists())


class TestWorkflowWiring(unittest.TestCase):
    def test_master_workflow_injects_additive_envelope(self):
        workflow = (ROOT / "workflows" / "archeaflow.nf").read_text(encoding="utf-8")
        self.assertIn("IDENTITY_REQUEST_DIGEST", workflow)
        self.assertIn("IDENTITY_FINALIZE_SUBMISSION", workflow)
        self.assertIn("request_params + [identity_envelope: matches[0]]", workflow)
        self.assertIn("ADAPTER_INTEGRATION(\n            ch_requests_with_identity", workflow)


class TestSubmittedAtPersistence(unittest.TestCase):
    FIXED_SUBMITTED_AT = "2026-11-26T03:04:05+00:00"

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.samplesheet = self.root / "samplesheet.csv"
        self.config = self.root / "identity_config.json"
        _write_samplesheet(
            self.samplesheet,
            [{"sample_id": "S1", "project_id": "P", "project_sample_key": "K1"}],
        )
        _write_config(self.config)
        self.work = self.root / "work"
        self.work.mkdir()
        (self.work / "S1_R1.fastq").write_bytes(b"@r1\nAC\n+\n!!\n")
        (self.work / "S1_R2.fastq").write_bytes(b"@r2\nGT\n+\n##\n")
        request_path = self.work / "request.json"
        request_path.write_text(
            json.dumps(_request("S1", "mag", "S1_R1.fastq", "S1_R2.fastq")),
            encoding="utf-8",
        )
        self.digest = self.root / "digest.json"
        ip._digest_request(
            _digest_args(
                self.samplesheet, request_path, self.config, self.digest, self.work
            )
        )

        original_clock = ip._utc_now_canonical
        ip._utc_now_canonical = lambda: self.FIXED_SUBMITTED_AT
        self.addCleanup(setattr, ip, "_utc_now_canonical", original_clock)

    def tearDown(self):
        self.temp.cleanup()

    def _finalize(self, *, resume: Path | None = None) -> dict:
        return ip._finalize_submission(
            _finalize_args(
                self.samplesheet,
                self.config,
                [self.digest],
                self.root / "artifacts",
                self.root / "envelopes",
                self.root / "summary.json",
                resume=resume,
            )
        )

    @staticmethod
    def _metadata(value: object) -> dict:
        return json.loads(value) if isinstance(value, str) else dict(value)

    def test_captured_once_and_mirrored_everywhere(self):
        summary = self._finalize()
        self.assertFalse(summary["resumed"])

        with (self.root / "artifacts" / "submission.tsv").open(encoding="utf-8") as handle:
            submission_row = next(csv.DictReader(handle, delimiter="\t"))
        self.assertEqual(
            self._metadata(submission_row["creation_metadata"])["submitted_at"],
            self.FIXED_SUBMITTED_AT,
        )
        self.assertEqual(
            self._metadata(summary["creation_metadata"])["submitted_at"],
            self.FIXED_SUBMITTED_AT,
        )
        self.assertEqual(
            self._metadata(summary["submission"]["creation_metadata"])["submitted_at"],
            self.FIXED_SUBMITTED_AT,
        )

        envelope_path = self.root / "envelopes" / summary["envelopes"][0]["name"]
        envelope = json.loads(envelope_path.read_text(encoding="utf-8"))
        self.assertEqual(
            self._metadata(envelope["submission"]["creation_metadata"])["submitted_at"],
            self.FIXED_SUBMITTED_AT,
        )
        self.assertEqual(envelope["submission_id"], summary["submission_id"])
        self.assertEqual(
            envelope["submission_request_fingerprint"],
            summary["submission_request_fingerprint"],
        )
        self.assertTrue(af.is_sha256_hex(summary["submission_request_fingerprint"]))

        def forbidden_clock() -> str:
            raise AssertionError("submitted_at must not be regenerated on resume")

        ip._utc_now_canonical = forbidden_clock
        resumed = self._finalize(resume=self.root / "summary.json")
        self.assertTrue(resumed["resumed"])
        self.assertEqual(resumed["submission_id"], summary["submission_id"])
        self.assertEqual(
            self._metadata(resumed["creation_metadata"])["submitted_at"],
            self.FIXED_SUBMITTED_AT,
        )

    def test_resume_rejects_envelope_timestamp_mismatch(self):
        self._finalize()
        summary_path = self.root / "summary.json"
        summary = json.loads(summary_path.read_text(encoding="utf-8"))
        envelope_path = self.root / "envelopes" / summary["envelopes"][0]["name"]
        envelope = json.loads(envelope_path.read_text(encoding="utf-8"))
        metadata = self._metadata(envelope["submission"]["creation_metadata"])
        metadata["submitted_at"] = "2026-11-26T09:09:09+00:00"
        envelope["submission"]["creation_metadata"] = af.canonical_json(metadata).decode("utf-8")
        envelope_path.write_text(af.canonical_json(envelope).decode("utf-8") + "\n", encoding="utf-8")

        with self.assertRaises(ip.ParentIdentityError) as caught:
            self._finalize(resume=summary_path)
        self.assertIn("submitted_at does not match", str(caught.exception))

    def test_resume_rejects_summary_without_timestamp(self):
        self._finalize()
        summary_path = self.root / "summary.json"
        summary = json.loads(summary_path.read_text(encoding="utf-8"))
        for holder in (summary, summary["submission"]):
            metadata = self._metadata(holder["creation_metadata"])
            metadata.pop("submitted_at", None)
            holder["creation_metadata"] = af.canonical_json(metadata).decode("utf-8")
        summary_path.write_text(af.canonical_json(summary).decode("utf-8") + "\n", encoding="utf-8")

        with self.assertRaises(ip.ParentIdentityError) as caught:
            self._finalize(resume=summary_path)
        self.assertIn("no submitted_at", str(caught.exception))

    def test_submitted_at_does_not_change_identity_or_digest_inputs(self):
        fixed_submission_id = "11111111-2222-4333-8444-555555555555"
        original_new_submission_id = ip.af.new_submission_id
        ip.af.new_submission_id = lambda: fixed_submission_id
        self.addCleanup(setattr, ip.af, "new_submission_id", original_new_submission_id)

        observed: list[tuple[dict, dict]] = []
        for index, clock in enumerate(
            ("2026-11-26T04:00:00+00:00", "2026-11-26T05:00:00+00:00")
        ):
            ip._utc_now_canonical = lambda value=clock: value
            digest_path = self.root / f"digest-{index}.json"
            ip._digest_request(
                _digest_args(
                    self.samplesheet,
                    self.root / "work" / "request.json",
                    self.config,
                    digest_path,
                    self.work,
                )
            )
            summary = ip._finalize_submission(
                _finalize_args(
                    self.samplesheet,
                    self.config,
                    [digest_path],
                    self.root / f"artifacts-{index}",
                    self.root / f"envelopes-{index}",
                    self.root / f"summary-{index}.json",
                )
            )
            observed.append(
                (json.loads(digest_path.read_text(encoding="utf-8")), summary)
            )

        first_digest, first_summary = observed[0]
        second_digest, second_summary = observed[1]
        self.assertEqual(first_digest, second_digest)
        self.assertEqual(first_summary["submission_id"], second_summary["submission_id"])
        self.assertEqual(
            first_summary["submission_request_fingerprint"],
            second_summary["submission_request_fingerprint"],
        )
        self.assertEqual(
            first_summary["envelopes"][0]["batch_request_fingerprint"],
            second_summary["envelopes"][0]["batch_request_fingerprint"],
        )
        self.assertNotEqual(
            self._metadata(first_summary["creation_metadata"])["submitted_at"],
            self._metadata(second_summary["creation_metadata"])["submitted_at"],
        )

    def test_finalize_cli_has_no_caller_supplied_timestamp(self):
        parser = ip.build_parser()
        finalize_parser = next(
            action.choices["finalize-submission"]
            for action in parser._actions
            if isinstance(action, argparse._SubParsersAction)
        )
        self.assertIsNone(
            next(
                (
                    action
                    for action in finalize_parser._actions
                    if action.dest == "submitted_at"
                ),
                None,
            )
        )


class TestPhase3PreflightClassification(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        self.root = self.base / "identity-root"
        self.work = self.base / "work"
        self.outdir = self.base / "results"
        for directory in (self.root, self.work, self.outdir):
            directory.mkdir()
        self.config = self.base / "identity_config.json"
        _write_config(self.config)

    def tearDown(self):
        self.temp.cleanup()

    def _args(self, rows: list[dict[str, str]]) -> SimpleNamespace:
        samplesheet = self.base / "samplesheet.csv"
        _write_samplesheet(samplesheet, rows)
        return SimpleNamespace(
            root=str(self.root),
            work_dir=str(self.work),
            outdir=str(self.outdir),
            base_dir=str(self.base),
            output=str(self.base / "preflight.json"),
            samplesheet=str(samplesheet),
            config=str(self.config),
        )

    def test_canonical_submission_mode_is_reported(self):
        payload = ip._phase3_preflight(
            self._args([{"sample_id": "S1", "project_id": "P", "project_sample_key": "K"}])
        )
        self.assertEqual(payload["submission_mode"], "canonical")
        self.assertEqual(payload["sample_count"], 1)
        self.assertEqual(payload["status"], "ok")

    def test_legacy_submission_mode_is_reported(self):
        payload = ip._phase3_preflight(self._args([{"sample_id": "OLD-1"}]))
        self.assertEqual(payload["submission_mode"], "legacy")
        self.assertEqual(payload["sample_count"], 1)
        self.assertEqual(payload["status"], "ok")

    def test_mixed_submission_is_rejected_before_root_checks(self):
        args = self._args(
            [
                {"sample_id": "S1", "project_id": "P", "project_sample_key": "K"},
                {"sample_id": "OLD-1"},
            ]
        )
        args.root = str(self.base)
        with self.assertRaises(ip.ParentIdentityError) as caught:
            ip._phase3_preflight(args)
        self.assertIn("consistently canonical or legacy-only", str(caught.exception))
        self.assertNotIn("inside identity root", str(caught.exception))
        self.assertFalse(Path(args.output).exists())


if __name__ == "__main__":
    unittest.main()
